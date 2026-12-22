"""Validate a local inventory, then print an allowlisted, reviewable summary."""
import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re

REQUIRED = "DEVTMPFS CGROUPS INOTIFY_USER SIGNALFD TIMERFD EPOLL UNIX SYSFS PROC_FS FHANDLE".split()
FEATURES = """IKCONFIG_PROC ARM64_4K_PAGES EFI EFI_STUB EFI_PARTITION BLK_DEV_INITRD
RD_GZIP RD_XZ RD_LZ4 RD_ZSTD EXT4_FS SCSI_HUFS SCSI_UFS_PISCES USB_XHCI_HCD USB_DWC3
USB_STORAGE USB_UAS R8168 USB_RTL8152 CONNECTIVITY_HI1105 DRM_HISI MALI_MIDGARD
USER_NS PID_NS NET_NS SECCOMP SECCOMP_FILTER CGROUP_PIDS CGROUP_BPF MEMCG PSI
RT_GROUP_SCHED SECURITY_ELFVERIFY SECURITY_APPARMOR SECURITY_UOS_MODULE_PROTECT
SYSFS_DEPRECATED FW_LOADER_USER_HELPER MODULE_SIG""".split()


def sha(data):
    return sha256(data).hexdigest()


def read_run(folder):
    meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if meta["ssh"] != 0 or meta["scp"] != 0 or not meta["complete"] or not meta["hash_match"]:
        raise ValueError("unsuccessful run")
    def checked_bytes(name, key):
        data = (folder / name).read_bytes()
        if sha(data) != meta[key + "_sha256"]:
            raise ValueError(f"hash mismatch for {name}")
        return data

    checked_bytes("probe.sh", "probe")
    checked_bytes("os-release", "os_release")
    log = checked_bytes("ssh.log", "ssh_log").decode("utf-8", "replace")
    if meta["os_release_sha256"] + "  /etc/os-release" not in log.splitlines():
        raise ValueError("SSH/SCP mismatch")
    if not log.rstrip().endswith("=== finished ==="):
        raise ValueError("missing end marker")
    for group in meta["groups"]:
        if not re.search(r"^=== " + re.escape(group) + r" ===$.*?^=== end " + re.escape(group) + r" ===$", log, re.M | re.S):
            raise ValueError(f"incomplete group {group}")
    return meta, log


def internal_summary(log):
    """Summarize observations, without treating a boot template as the live initrd."""
    def unique(pattern):
        found = re.findall(pattern, log, re.M)
        return found[0] if len(found) == 1 else None

    summary = {
        "current": unique(r"^ab-config Current (Roota|Rootb)$"),
        "backup": unique(r"^ab-config Backup (Roota|Rootb)$"),
        "boot_directory_readable": {"not readable": False, "readable": True}.get(
            unique(r"^(not readable|readable) /boot$")),
        "data_available_bytes": None,
        "largest_gap_upper_bound_bytes": None,
        "kernel_loop_builtin_observed": "CONFIG_BLK_DEV_LOOP=y" in log.splitlines(),
        "template_hashes": {},
    }
    data = unique(r"^/dev/sd[a-z]\d+\s+\d+\s+\d+\s+(\d+)\s+\d+% /data$")
    if data is not None:
        summary["data_available_bytes"] = int(data)
    for path in ("init", "scripts/local"):
        digest = unique(r"^([a-f0-9]{64})  /usr/share/initramfs-tools/" + path + "$")
        if digest:
            summary["template_hashes"][path] = digest
    disk = unique(r"^root parent (sd[a-z])$")
    if disk:
        size = unique(r"^/sys/class/block/" + disk + r"/size: (\d+)$")
        spans = sorted((int(s), int(n)) for s, n in re.findall(
            r"^sectors " + disk + r"\d+ (\d+) (\d+)$", log, re.M))
        # Include both disk edges. GPT metadata occupies part of those gaps.
        if spans and size and all(length > 0 for _, length in spans):
            starts = [start for start, _ in spans] + [int(size)]
            ends = [0] + [start + length for start, length in spans]
            gaps = [start - end for start, end in zip(starts, ends)]
            if min(gaps) >= 0:
                summary["largest_gap_upper_bound_bytes"] = max(gaps) * 512
    return summary


def authorization_summary(log):
    """Keep observed UOS status fields only. Missing replies convey no permission decision."""
    def field(name, pattern):
        values = re.findall(r"^" + name + " " + pattern + r"$", log, re.M)
        return values[0] if len(values) == 1 else None

    def flag(name):
        return {"true": True, "false": False}.get(field(name, r"b (true|false)"))

    state = field("AuthorizationState", r"i (-?[0-9]{1,2})")
    end = field("ValidityEnd", r's "([0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2})(?: [0-9:]{5,8})?"')
    if end:
        try:
            end = date(*map(int, re.split(r"[-/]", end))).isoformat()
        except ValueError:
            end = None
    return {
        "authorization_state": int(state) if state is not None else None,
        "validity_end_date": end,
        "developer_mode": flag("DeveloperMode"),
        "device_unlocked": flag("DeviceUnlocked"),
    }


def summarize(meta, log):
    result = {key: meta[key] for key in ("start_utc", "end_utc", "groups", "probe_sha256",
                                          "os_release_sha256", "ssh_log_sha256")}
    result["ssh_scp_verified"] = True
    if "authorization" in meta["groups"]:
        group = log.partition("=== authorization ===\n")[2].partition("=== end authorization ===")[0]
        result["authorization"] = authorization_summary(group)
    if "internal" in meta["groups"]:
        group = log.partition("=== internal ===\n")[2].partition("=== end internal ===")[0]
        result["internal"] = internal_summary(group)
    if "kernel" in meta["groups"]:
        section = log.partition("## Kernel configuration\n")[2].partition("=== end kernel ===")[0]
        values = dict(re.findall(r"^CONFIG_(\w+)=(y|m|n)$", section, re.M))
        values.update(dict.fromkeys(re.findall(r"^# CONFIG_(\w+) is not set$", section, re.M), "n"))
        result["systemd_255_config_check"] = {k: values.get(k) for k in REQUIRED}
        result["kernel_features"] = {k: values.get(k) for k in FEATURES}
        result["dt_compatible_lines"] = len(re.findall("^DT ", log, re.M))
        result["driver_bindings"] = len(re.findall("^BIND ", log, re.M))
    # Only firmware and package files explicitly covered by probes, never user paths.
    pattern = (r"^([a-f0-9]{64})  (/(?:usr/lib/(?:aarch64-linux-gnu/)?lib(?:mali|ssl|crypto|c_secshared)[.a-z0-9_]+"
               r"|sbin/wpa_supplicant|usr/bin/hciattach|vendor/firmware/hi1105/pilot/[\w.]+"
               r"|vendor/etc/cfg_noah_nr_vb.ini|vendor/1103start.sh|lib/firmware/hifi_6405_imedia150_devkit_hisi.img))$")
    result["vendor_sha256"] = {path: digest for digest, path in re.findall(pattern, log, re.M)}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(summarize(*read_run(parser.parse_args().folder)), indent=2))
