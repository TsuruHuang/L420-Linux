"""Read-only inspection of the factory L420 boot files, with explicit sudo opt-in."""
import argparse
from collections import Counter
import getpass
import json
import os
import re
import stat
import struct
import subprocess
import sys
import zlib

if __package__:
    from . import collect, boot_archive
else:
    import collect, boot_archive

RELEASE = '5.4.96-arm64-desktop'
SUDO = "LC_ALL=C /usr/bin/sudo -k -S -p '' "
DIRS = ('/boot', '/boot/grub', '/boot/efi/EFI', '/boot/efi/EFI/BOOT')
NAMES = re.compile(r'(?i)(?:grub|EFI|BOOT|deepin|uos|Huawei|grubenv|custom\.cfg|grub\.cfg|'
                   r'(?:grub|boot|shim|mm|fb)aa64\.efi|'
                   r'(?:vmlinuz|config|initrd\.img)(?:-5\.4\.96-arm64-desktop)?(?:\.old)?)')


def command_runner(target, secret, *, timeout=180):
    ssh = collect.program("ssh", True)
    opts = [*collect.OPTIONS, "-o", "PreferredAuthentications=password",
            "-o", "ForwardX11=no", "-o", "ControlPath=none", "-T", target]
    env = dict(os.environ, SSH_ASKPASS=(collect.ROOT / 'scripts/askpass.sh').as_posix(),
               SSH_ASKPASS_REQUIRE='force', DISPLAY='local:0', KIRIN_ONESHOT=secret)

    def run(command):
        stdin = secret.encode() + b"\n" if command.startswith(SUDO) else b""
        result = subprocess.run([ssh, *opts, command], env=env, input=stdin,
                                capture_output=True, timeout=timeout)
        if result.returncode:
            msg = result.stderr.lower()
            reason = next((x for x in [b"incorrect password", b"password is required", b"not allowed",
                                       b"not in the sudoers", b"permission denied", b"no such file",
                                       b"must have a tty", b"host key verification failed", b"timed out"]
                           if x in msg), b"unclassified")
            raise SystemExit(f"Read failed ({result.returncode}, {reason.decode()}). Raw output withheld.")
        return result.stdout

    return run


def inventory(run, list_files=True):
    rules = run(SUDO + "-l")
    result = {"sudo_list_ok": True, "all_rule_observed": bool(
        re.search(rb"^\s*\(ALL(?:\s*:\s*ALL)?\)\s+(?:NOPASSWD:\s*)?ALL\s*$", rules, re.M))}
    print("sudo -l succeeded, ALL rule observed:", result["all_rule_observed"], flush=True)
    if run("uname -r").strip() != RELEASE.encode():
        raise SystemExit("Running kernel changed. Review fixed file names before proceeding.")
    result["release"] = RELEASE
    if not list_files:
        return result
    result["visible"] = {}
    for path in DIRS:
        names = run(SUDO + "-- /bin/ls -1A -- " + path).decode("ascii", "replace").splitlines()
        result["visible"][path] = [name for name in names if NAMES.fullmatch(name)]
    return result


EFI = DIRS[3]
KERNEL = "/boot/vmlinuz-" + RELEASE
INITRD = "/boot/initrd.img-" + RELEASE
MENU = "/boot/grub/grub.cfg"
ENV = "/boot/grub/grubenv"
STUB = EFI + "/grub.cfg"
FILES = (STUB, MENU, ENV, EFI + "/grubaa64.efi", EFI + "/bootaa64.efi", KERNEL, INITRD)


def read_checked(run):
    """Only regular files at fixed paths. Split the stream by size and check each hash."""
    paths = ' '.join(FILES)
    rows = run(SUDO + "-- /usr/bin/stat -c '%f %s' -- " + paths).splitlines()
    stat_rows = [r for r in rows if re.fullmatch(rb"[0-9a-fA-F]+ [0-9]+", r)]
    if len(stat_rows) != len(FILES):
        raise ValueError(f"unexpected stat output, {len(stat_rows)} valid of {len(rows)}, "
                         f"lengths {[len(r) for r in rows[:12]]}")
    sizes = []
    for row in stat_rows:
        mode, size = row.split()
        if not stat.S_ISREG(int(mode, 16)) or not 0 < int(size) <= 200 * 1024**2:
            raise ValueError("unexpected file type or size")
        sizes.append(int(size))
    if sum(sizes) > 320 * 1024**2:
        raise ValueError("unexpected total size")
    hashes = [r for r in run(SUDO + "-- /usr/bin/sha256sum -- " + paths).splitlines()
              if re.fullmatch(rb'[0-9a-f]{64}  /boot/.*', r)]
    print("Reading verified-size boot files in memory, bytes:", sum(sizes), flush=True)
    raw = run(SUDO + "-- /bin/cat -- " + paths)
    if len(raw) < sum(sizes) or len(hashes) != len(FILES):
        raise ValueError(f"unexpected stream size {len(raw)} or hash count {len(hashes)}")
    # Ignore any session banner only if every resulting file passes its independent hash.
    extra = len(raw) - sum(sizes)
    if extra > 4096 or sizes[0] > 65536:
        raise ValueError('unexpected banner or EFI configuration size')
    pos = next((i for i in range(extra + 1)
                if hashes[0].startswith(collect.digest(raw[i:i + sizes[0]]).encode())), None)
    if pos is None:
        raise ValueError("no verified EFI configuration in transfer")
    if extra:
        print("Filtered session bytes before/after:", pos, extra - pos, flush=True)
    files = {}
    for path, size, row in zip(FILES, sizes, hashes):
        data = raw[pos:pos + size]
        if (collect.digest(data) + "  " + path).encode() != row:
            raise ValueError("changed file or invalid transfer: " + path)
        files[path] = data
        pos += size
    return files


def pe_info(data):
    """Report PE certificate table presence only, not signature validity."""
    if not data.startswith(b'MZ') or len(data) < 64:
        return None
    pos, = struct.unpack_from('<I', data, 60)
    if data[pos:pos + 4] != b'PE\0\0' or pos + 176 > len(data):
        return None
    if data[pos + 24:pos + 26] != b'\x0b\x02':
        return None
    offset, size = struct.unpack_from('<II', data, pos + 24 + 112 + 4 * 8)
    return {'arm64': data[pos + 4:pos + 6] == b'\x64\xaa',
            'has_certificate_table': bool(offset and size >= 8 and offset + size <= len(data))}


def kernel_info(raw):
    image = raw
    result = {'gzip': raw.startswith(b'\x1f\x8b')}
    if result['gzip']:
        stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
        image = stream.decompress(raw, 128 * 1024**2)
        if not stream.eof:
            raise ValueError("oversized or incomplete gzip kernel")
        result['bytes_after_first_stream'] = len(stream.unused_data)
    result.update(image_bytes=len(image), arm64_magic=image[56:60] == b'ARM\x64',
                  pe=pe_info(image), contains_expected_release=b'Linux version ' + RELEASE.encode() in image)
    return result


def arg_diff(args, running):
    """Report known option names without reporting values, in particular IDs."""
    known = {'last_bootup_keypoint', 'reboot_reason', 'exception_subtype', 'spec_info', 'mntn_switch',
             'normal_reset_type', 'DEEPIN_GFXMODE', 'boot_slice', 'splash', 'quiet', 'root', 'resume',
             'ima_appraise', 'boardid', 'kce_status', 'efuse_status', 'libahci.ignore_sss',
             'vt.handoff', 'ro', 'rw', 'console', 'earlycon', 'systemd.force-hibernate'}

    def names(tokens):
        result = []
        for token in tokens:
            name = token.split('=')[0]
            result.append(name if name in known else ('variable' if '$' in token else 'other'))
        return result

    clean = [s for s in running if not s.startswith('BOOT_IMAGE=')]
    kernel_arg = 'BOOT_IMAGE=' + KERNEL[5:]
    after = running[running.index(kernel_arg) + 1:] if kernel_arg in running else None
    def normalize(tokens):
        return [s if not s.startswith('DEEPIN_GFXMODE=') else 'DEEPIN_GFXMODE=' for s in tokens]

    return {'menu_only': names((Counter(args) - Counter(clean)).elements()),
            'running_only': names((Counter(clean) - Counter(args)).elements()),
            'gfxmode_uses_variable': any(s.startswith('DEEPIN_GFXMODE=') and '$' in s for s in args),
            'matches_after_boot_image': args == after,
            'matches_after_boot_image_except_gfxmode': after is not None and normalize(args) == normalize(after)}


def inspect_grub(files, cmdline, labels):
    def vol(value):
        key = value.removeprefix('UUID=').lower()
        return labels.get(key, 'other')

    cfg = files[MENU].decode('utf8', 'replace')
    stub = files[STUB].decode('utf8', 'replace')
    actual = cmdline.decode('utf8', 'replace').strip().split()
    result = {'stub_lines': boot_archive.markers(files[STUB], {
        'search': r'\bsearch', 'prefix_grub': r'prefix=.*/grub', 'configfile': r'\bconfigfile\b.*grub.cfg'}),
        'stub_mentions_boot_uuid': any(uid in stub.lower() and name == 'Boot' for uid, name in labels.items()),
        'lines': boot_archive.markers(files[MENU], {
            'next_entry': r'\bnext_entry\b', 'save_env': r'\bsave_env\b',
            'clear_next': r'^\s*set next_entry=(?:"")?\s*$', 'save_next': r'save_env next_entry',
            'source_custom': r'^\s*source .*custom\.cfg', 'set_default_next': r'default=.*next_entry',
            'load_env': r'\bload_env\b', 'saved_entry': r'\bsaved_entry\b',
            'default_0': r'^\s*set default=["\x27]?0\b', 'timeout_1': r'^\s*set timeout=["\x27]?1\b',
            'superusers': r'\bsuperusers\b', 'password_directive': r'^\s*password(?:_pbkdf2)?\s',
            'custom_cfg': r'custom\.cfg', 'menuentry': r'^\s*menuentry\s',
            'submenu': r'^\s*submenu\s', 'devicetree': r'^\s*devicetree\s',
            'configfile': r'^\s*configfile\s', 'recovery': r'(?i)recovery|restore|rollback'}),
        'grubenv_nonempty': {}, 'linux': [], 'initrd': [],
        'cmdline_kernel_matches': 'BOOT_IMAGE=' + KERNEL[5:] in actual}
    for key in ('next_entry', 'saved_entry', 'prev_saved_entry', 'recordfail', 'boot_success'):
        result['grubenv_nonempty'][key] = bool(re.search(rb'(?m)^' + key.encode() + rb'=[^\s]+', files[ENV]))
    for n, line in enumerate(cfg.splitlines(), 1):
        parts = line.split()
        if len(parts) < 2:
            continue
        if parts[0] in ('linux', 'linuxefi'):
            args = parts[2:]
            root = next((arg[5:] for arg in args if arg.startswith('root=')), '')
            result['linux'].append({
                'line': n, 'running_kernel_name': parts[1] == KERNEL[5:],
                'volume': vol(root), 'matches_cmdline_excluding_boot_image':
                    args == [s for s in actual if not s.startswith('BOOT_IMAGE=')],
                'comparison': arg_diff(args, actual),
                'flags': [s for s in ('ro', 'rw', 'fsck.mode=force', 'fsck.repair=yes',
                                       'systemd.force-hibernate=1', 'resume=/dev/sdd7', 'recovery') if s in args],
                'loop_arg': any(s.startswith('loop=') for s in args)})
        if parts[0] in ('initrd', 'initrdefi'):
            result['initrd'].append({'line': n, 'paired_filename': INITRD[5:] in parts[1:],
                                     'argument_count': len(parts) - 1})
    return result


def audit(run):
    info = inventory(run, list_files=False)
    labels = {}
    for row in run("lsblk -nro UUID,LABEL").decode("ascii", "replace").splitlines():
        if re.fullmatch(r'[a-fA-F0-9-]{36}\s+(?:Roota|Rootb|Boot|_dde_data|Backup|SWAP)', row.strip()):
            uid, label = row.split()
            labels[uid.lower()] = label
    cmdline = run("/bin/cat /proc/cmdline")
    files = read_checked(run)
    info['verified_files'] = {p: {'sha256': collect.digest(b), 'bytes': len(b)} for p, b in files.items()}
    info['pe'] = {p: pe_info(b) for p, b in files.items() if p.endswith('.efi')}
    info['kernel'] = kernel_info(files[KERNEL])
    info['grub'] = inspect_grub(files, cmdline, labels)
    info['initrd'] = boot_archive.inspect_initrd(files[INITRD], labels)
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target")
    parser.add_argument("--password", required=True, action="store_true",
                        help="use the SSH password for sudo, via stdin only")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--inventory", action="store_true")
    mode.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*", args.target):
        parser.error("invalid user@host")
    if not sys.stdin.isatty():
        parser.error("use a terminal for hidden password entry")
    run = command_runner(args.target, getpass.getpass("SSH password: "))
    result = {"start_utc": collect.timestamp(), **(inventory(run) if args.inventory else audit(run))}
    result["end_utc"] = collect.timestamp()
    folder = collect.ROOT / "logs" / result["start_utc"]
    folder.mkdir(mode=0o700)
    data = json.dumps(result, indent=2)
    (folder / "boot.json").write_text(data + "\n", encoding="utf8", newline="\n")
    print("Filtered summary:", folder / "boot.json")


if __name__ == "__main__":
    main()
