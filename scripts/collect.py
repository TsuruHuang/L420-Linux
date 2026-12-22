"""Host-side read-only inventory via OpenSSH. Standard library only."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ("system", "kernel", "boot", "devices", "drivers", "policy", "trace")
EXTRA_GROUPS = ("internal", "authorization", "activation-traces")
OPTIONS = ["-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
           "-o", "NumberOfPasswordPrompts=1", "-o", "ConnectTimeout=10",
           "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no",
           "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2"]
REMOTE = "/etc/os-release"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def timestamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")


def program(name, password):
    if password and os.name == "nt":
        git = Path(shutil.which("git") or "")
        path = git.parent.parent / "usr/bin" / (name + ".exe")
        if not path.is_file():
            raise SystemExit("Password mode on Windows needs Git for Windows on PATH.")
        return str(path)
    return name


def build_probe(groups):
    parts = ["export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin",
             "section() { printf '\\n## %s\\n' \"$1\"; }",
             "show() { for p do printf '%s: ' \"$p\"; cat \"$p\"; printf '\\n'; done; }",
             "date -u; uname -mrs; sha256sum /etc/os-release"]
    for group in groups:
        if group not in GROUPS + EXTRA_GROUPS:
            raise ValueError(group)
        source = (ROOT / "probes" / (group + ".sh")).read_text(encoding="utf-8")
        parts.extend(["echo '=== " + group + " ==='", "(", source, ") 2>&1",
                      "echo '=== end " + group + " ==='"])
    parts.append("echo '=== finished ==='\n")
    return "\n".join(parts).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="user@hostname or user@IPv4, already in known_hosts")
    parser.add_argument("--port", type=int, default=22)
    parser.add_argument("--password", action="store_true", help="prompt once in this terminal")
    parser.add_argument("--only", nargs="+", choices=GROUPS + EXTRA_GROUPS)
    parser.add_argument("--smoke", action="store_true", help="SSH and SCP hash check only")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*", args.target) or not 1 <= args.port <= 65535:
        parser.error("invalid user@host or port")
    groups = [] if args.smoke else (args.only or GROUPS)
    probe = build_probe(groups)
    ssh, scp = (program(n, args.password) for n in ("ssh", "scp"))
    env = os.environ.copy()
    options = OPTIONS + ["-o", "Port=" + str(args.port)]
    if args.password:
        if not sys.stdin.isatty():
            parser.error("use a terminal for hidden password entry")
        env.update(SSH_ASKPASS=str(ROOT / "scripts/askpass.sh").replace("\\", "/"),
                   SSH_ASKPASS_REQUIRE="force", DISPLAY="local:0",
                   KIRIN_ONESHOT=getpass.getpass("SSH password: "))
        options.extend(["-o", "PreferredAuthentications=password"])
    else:
        options.extend(["-o", "BatchMode=yes"])
    start = timestamp()
    out = ROOT / "logs" / start
    out.mkdir(parents=True, mode=0o700)
    (out / "probe.sh").write_bytes(probe)
    info = {"start_utc": start, "groups": groups, "probe_sha256": digest(probe),
            "ssh": None, "complete": False, "scp": None, "hash_match": False}
    try:
        for name, command in [
            ("ssh", [ssh, *options, "-T", args.target, "sh -s"]),
            ("scp", [scp, *options, "-q", args.target + ":" + REMOTE, "os-release"]),
        ]:
            print(name, "->", out.name, flush=True)
            with (out / (name + ".log")).open("wb") as log, (out / (name + ".err")).open("wb") as err:
                result = subprocess.run(command, env=env, cwd=out, stdout=log, stderr=err,
                                        input=probe if name == "ssh" else b"", timeout=150)
            info[name] = result.returncode
            if result.returncode:
                raise SystemExit(f"{name} failed, see {out / (name + '.err')}")
            if name == "ssh":
                raw = (out / "ssh.log").read_bytes()
                info["ssh_log_sha256"] = digest(raw)
                info["complete"] = raw.rstrip().endswith(b"=== finished ===") and all(
                    f"=== end {g} ===".encode() in raw for g in groups)
                if not info["complete"]:
                    raise SystemExit("Incomplete inventory")
        copied = digest((out / "os-release").read_bytes())
        info["os_release_sha256"] = copied
        info["hash_match"] = f"{copied}  {REMOTE}".encode() in raw.splitlines()
        if not info["hash_match"]:
            raise SystemExit("SCP hash mismatch")
        print("SSH inventory complete, SCP SHA-256 verified. Review per-command errors in ssh.log.")
    finally:
        env.pop("KIRIN_ONESHOT", None)
        info["end_utc"] = timestamp()
        (out / "manifest.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
