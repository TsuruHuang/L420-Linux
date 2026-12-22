import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import collect, inspect_run, verify_inputs


class InventoryTests(unittest.TestCase):
    def test_allowed_groups_only(self):
        with self.assertRaises(ValueError):
            collect.build_probe(["../other"])
        probe = collect.build_probe(["boot"])
        self.assertIn(b"=== end boot ===", probe)
        self.assertNotIn(b"=== kernel ===", probe)
        self.assertNotIn(b"\r", collect.build_probe(collect.GROUPS))

    def test_syntax_if_bash_available(self):
        git = Path(shutil.which("git") or "")
        bash = git.parent.parent / "usr/bin/bash.exe"
        binary = str(bash) if bash.is_file() else shutil.which("bash")
        if not binary:
            self.skipTest("bash unavailable")
        subprocess.run([binary, "-n"], input=collect.build_probe(collect.GROUPS + collect.EXTRA_GROUPS), check=True)

    def test_read_only_regression_guard(self):
        # A small tripwire for accidental changes, never a substitute for review.
        data = collect.build_probe(collect.GROUPS + collect.EXTRA_GROUPS).decode()
        self.assertEqual([row for row in data.splitlines() if row.startswith("sudo ")],
                         ["sudo -n -l </dev/null"])
        self.assertNotRegex(data, r"(?m)^\s*(?:mount|umount|dd|mkfs|rm|cp|mv|tee|reboot|modprobe|insmod|curl|wget|iw|nmcli|apt|grub-reboot|grub-editenv)\b")
        self.assertNotRegex(data, r">\s*/(?:dev|proc|sys|boot|etc|tmp)/")

    def simulate(self, base, copied=b"demo", complete=True, ssh_code=0):
        def run(command, **kwargs):
            self.assertIn("StrictHostKeyChecking=yes", command)
            if command[0] == "ssh":
                self.assertIn(b"=== system ===", kwargs["input"])
                log = collect.digest(b"demo") + "  /etc/os-release\n=== system ===\n"
                if complete:
                    log += "=== end system ===\n=== finished ===\n"
                kwargs["stdout"].write(log.encode())
                return subprocess.CompletedProcess(command, ssh_code)
            self.assertEqual(command[0], "scp")
            self.assertEqual(command[-2:], ["test@localhost:/etc/os-release", "os-release"])
            (kwargs["cwd"] / "os-release").write_bytes(copied)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(collect, "ROOT", base), patch("sys.argv", ["collect", "test@localhost", "--only", "system"]), \
                patch.object(collect.subprocess, "run", side_effect=run):
            (base / "probes").mkdir()
            (base / "probes/system.sh").write_text("uname -r\n")
            collect.main()

    def test_round_trip_and_tampering(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.simulate(base)
            folder, = (base / "logs").iterdir()
            out = inspect_run.summarize(*inspect_run.read_run(folder))
            self.assertTrue(out["ssh_scp_verified"])
            self.assertNotIn("test@localhost", json.dumps(out))
            (folder / "probe.sh").write_text("changed")
            with self.assertRaisesRegex(ValueError, "probe.sh"):
                inspect_run.read_run(folder)

    def test_transfer_failures(self):
        for case in ({"complete": False}, {"copied": b"wrong"}, {"ssh_code": 255}):
            with self.subTest(case=case), TemporaryDirectory() as tmp:
                with self.assertRaises(SystemExit):
                    self.simulate(Path(tmp), **case)
                folder, = (Path(tmp) / "logs").iterdir()
                with self.assertRaises(ValueError):
                    inspect_run.read_run(folder)

    def test_missing_config_is_unknown(self):
        result = inspect_run.summarize(dict.fromkeys(
            ["start_utc", "end_utc", "probe_sha256", "ssh_log_sha256", "os_release_sha256"]) |
            {"groups": ["kernel"]}, "## Kernel configuration\n# CONFIG_PSI is not set\nCONFIG_EFI=y\n")
        self.assertEqual(result["kernel_features"]["PSI"], "n")
        self.assertEqual(result["kernel_features"]["EFI"], "y")
        self.assertIsNone(result["kernel_features"]["RD_ZSTD"])

    def test_invalid_binary(self):
        with self.assertRaises(ValueError):
            verify_inputs.exports(b"wrong format")

    def test_internal_plan_separates_volume_space_from_unallocated_space(self):
        log = """root parent sdd
/sys/class/block/sdd/size: 997539840
sectors sdd1 2048 614400
sectors sdd2 616448 3145728
sectors sdd3 3762176 52428800
sectors sdd4 56190976 52428800
sectors sdd5 108619776 815519744
sectors sdd6 924139520 39845888
sectors sdd7 963985408 33552384
/dev/sdd5      409919160320 2545356800 386479722496   1% /data
not readable /boot
ab-config Current Roota
ab-config Backup Rootb
CONFIG_BLK_DEV_LOOP=y
"""
        facts = inspect_run.internal_summary(log)
        self.assertEqual(facts["backup"], "Rootb")
        self.assertEqual(facts["current"], "Roota")
        self.assertEqual(facts["largest_gap_upper_bound_bytes"], 1048576)
        self.assertEqual(facts["data_available_bytes"], 386479722496)
        self.assertIs(facts["boot_directory_readable"], False)
        self.assertTrue(facts["kernel_loop_builtin_observed"])

    def test_ambiguous_mapping_and_invalid_geometry(self):
        log = """root parent sdd
/sys/class/block/sdd/size: 1024
sectors sdd1 100 500
sectors sdd2 200 300
ab-config Backup Roota
ab-config Backup Rootb
"""
        facts = inspect_run.internal_summary(log)
        for key in ("current", "backup", "data_available_bytes", "largest_gap_upper_bound_bytes",
                    "boot_directory_readable"):
            self.assertIsNone(facts[key])

    def test_internal_probe_opt_in(self):
        self.assertNotIn(b"=== internal ===", collect.build_probe(collect.GROUPS))
        probe = collect.build_probe(["internal"])
        self.assertIn(b"ab-recovery.json", probe)
        self.assertNotIn(b"sudo ", probe)
        self.assertNotIn(b"busctl call", probe)

    def test_authorization_opt_in_and_read_only(self):
        self.assertNotIn(b"=== authorization ===", collect.build_probe(collect.GROUPS))
        probe = collect.build_probe(["authorization"]).decode()
        self.assertNotIn("sudo ", probe)
        self.assertIn("--auto-start=no", probe)
        self.assertNotRegex(probe, r"ActiveCode|GetAll|set-property|uos-activator(-cmd)?\s+-")
        python_code = probe.split("python3 -I -B -S -c '\n", 1)[1].split("\n'", 1)[0]
        compile(python_code, "authorization.sh", "exec")

    def test_activation_traces_opt_in_and_sensitive_files_metadata_only(self):
        self.assertNotIn(b"=== activation-traces ===", collect.build_probe(collect.GROUPS))
        probe = collect.build_probe(["activation-traces"]).decode()
        parts = probe.split("python3 -I -B -S -c '\n")[1:]
        self.assertEqual(len(parts), 2)
        code, filtered = [part.split("\n'", 1)[0] for part in parts]
        compile(code, "activation-traces.sh", "exec")
        compile(filtered, "activation-traces.sh", "exec")
        self.assertIn("follow_symlinks=False", code)
        self.assertIn("os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY", code)
        self.assertNotRegex(code, r"\bread\w*\(|(?<!os\.)\bopen\(")
        self.assertNotIn("pw", filtered)
        self.assertEqual(re.findall(r' tail\("([^"]+)"', filtered),
                         ["/var/log/dpkg.log", "/tmp/uos-openroot-last.log"])
        self.assertNotIn("print(rows", filtered)
        self.assertNotRegex(probe, r"sudo |https?://|uos-activator(-cmd)?\s+-")
        self.assertEqual(re.findall(r"subprocess\.run\((\[.*?\])", filtered),
                         ['["dpkg", "--verify-format=rpm", "--verify", package]'])

    def test_authorization_summary_does_not_assume_developer_access(self):
        log = ('AuthorizationState i 4\nValidityEnd s "2001-02-03 12:00:00"\n'
               'com.deepin.sync.Helper owner unavailable 1\nActiveCode s "do-not-copy"\n')
        result = inspect_run.authorization_summary(log)
        self.assertEqual(result, {"authorization_state": 4, "validity_end_date": "2001-02-03",
                                  "developer_mode": None, "device_unlocked": None})
        result = inspect_run.authorization_summary(log + "AuthorizationState i 3\nDeveloperMode b false\n")
        self.assertIsNone(result["authorization_state"])
        self.assertIs(result["developer_mode"], False)

    def test_authorization_dates(self):
        for raw, expected in [("2001/2/3", "2001-02-03"), ("2025-02-29", None), ("", None)]:
            result = inspect_run.authorization_summary(f'ValidityEnd s "{raw}"')
            self.assertEqual(result["validity_end_date"], expected)
