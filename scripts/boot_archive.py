"""Inspect UOS initramfs in host memory. No extraction, execution or devices."""
import gzip
import lzma
import re
import stat
import struct
from hashlib import sha256

LIMIT = 384 * 1024 * 1024
NEWC = (b'070701', b'070702')
BLOCK = 8 * 1024 * 1024


def unpack(data):
    if data.startswith(b'\x02\x21\x4c\x18'):  # legacy lz4 used by initramfs-tools
        import lz4.block
        pos = 4
        out = bytearray()
        while pos < len(data):
            if data[pos] == 0 and not data[pos:].strip(b'\0'):
                break
            size, = struct.unpack_from('<I', data, pos)
            pos += 4
            if size <= 0 or size > BLOCK + BLOCK // 255 + 16 or pos + size > len(data):
                raise ValueError('invalid lz4 block length')
            out.extend(lz4.block.decompress(data[pos:pos + size], uncompressed_size=BLOCK))
            pos += size
            if len(out) > LIMIT:
                raise ValueError('initrd too large')
        return 'lz4-legacy', bytes(out)
    if data.startswith(b'\x04\x22\x4d\x18'):
        import lz4.frame
        dec = lz4.frame.LZ4FrameDecompressor()
        out = dec.decompress(data, max_length=LIMIT + 1)
        if not dec.eof or dec.unused_data and dec.unused_data.strip(b'\0'):
            raise ValueError('incomplete or trailing lz4 frame')
        return 'lz4', out
    if data.startswith(b'\x1f\x8b'):
        from io import BytesIO
        with gzip.GzipFile(fileobj=BytesIO(data)) as stream:
            return 'gzip', stream.read(LIMIT + 1)
    if data.startswith(b'\xfd7zXZ\0'):
        dec = lzma.LZMADecompressor(memlimit=LIMIT)
        out = dec.decompress(data, max_length=LIMIT + 1)
        if not dec.eof or dec.unused_data and dec.unused_data.strip(b'\0'):
            raise ValueError('incomplete or trailing xz stream')
        return 'xz', out
    raise ValueError('unrecognized initramfs compression')


def members(data):
    """Read concatenated newc archives, allowing a final compressed part."""
    formats, files = [], {}
    pos = 0
    compressed = False
    while True:
        while pos < len(data) and data[pos] == 0:
            pos += 1
        if pos == len(data):
            if not files:
                raise ValueError('empty initramfs')
            return formats, files
        if not data.startswith(NEWC, pos):
            if compressed:
                raise ValueError('unexpected initramfs contents')
            kind, data = unpack(data[pos:])
            if len(data) > LIMIT:
                raise ValueError('initrd too large')
            compressed = True
            formats.append(kind)
            pos = 0
            continue
        formats.append('newc')
        links = {}
        while True:
            hdr = data[pos:pos + 110]
            if len(hdr) != 110 or not hdr.startswith(NEWC):
                raise ValueError('incomplete newc header')
            mode, length, namesize = (int(hdr[off:off + 8], 16) for off in (14, 54, 94))
            pos += 110
            name = data[pos:pos + namesize]
            if not (0 < namesize <= 4096 and name.endswith(b'\0')) or b'\0' in name[:-1]:
                raise ValueError('invalid newc name')
            name = name[:-1].decode('utf8', 'surrogateescape').removeprefix('./')
            pos = (pos + namesize + 3) & ~3
            if length < 0 or pos + length > len(data):
                raise ValueError('truncated newc payload')
            content = data[pos:pos + length]
            pos = (pos + length + 3) & ~3
            if name == 'TRAILER!!!':
                break
            if name.startswith('/') or '..' in name.split('/'):
                raise ValueError('unexpected newc path')
            if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                files[name] = (mode, content)
                # BusyBox applets are frequently represented by newc hard links.
                # Only one record in the group carries their shared executable.
                if stat.S_ISREG(mode) and int(hdr[38:46], 16) > 1:
                    key = (hdr[6:14], hdr[62:78])
                    links.setdefault(key, []).append(name)
        for names in links.values():
            payloads = {files[n][1] for n in names if files[n][1]}
            if len(payloads) > 1:
                raise ValueError("inconsistent hard link payloads")
            if payloads:
                payload = payloads.pop()
                for n in names:
                    files[n] = (files[n][0], payload)


def markers(data, patterns):
    lines = data.decode('utf8', 'replace').splitlines()
    return {label: [n for n, line in enumerate(lines, 1)
                    if not line.lstrip().startswith('#') and re.search(pattern, line)]
            for label, pattern in patterns.items()}


CHECKS = {
    'init': {'loop': r'^\s*loop=\*\)', 'live_local_switch': 'BOOT=local',
             'mountroot': r'^\s*mountroot$', 'uos_config_init': r'^\s*uos_config_init',
             'boot_fstab': 'read_fstab_entry /boot', 'default_init': 'init=/sbin/init',
             'source_local': r'^\s*\.\s+/scripts/local', 'run_init': r'\brun-init\b',
             'resume': 'resume=', 'noresume': 'noresume', 'fsck': r'fsck\.', 'security': 'elfverify|securityfs'},
    'scripts/local': {'checkfs': r'checkfs "\$\{ROOT\}"', 'no_loop': r'-z "\$LOOP"',
                      'rw_flag': r'roflag=-w', 'outer_mount': r'mount .*"\$\{ROOT\}"',
                      'host_move': r'mount -o move .*/host', 'missing': r'ALERT!.*LOOP',
                      'loop_find': 'losetup -f', 'loop_attach': r'losetup .*"/host/',
                      'image_mount': r'mount .*LOOPFLAGS.*loopdev', 'host_dir': r'-d "\$rootmnt/host"'},
    'scripts/functions': {'checkfs': r'^_?checkfs\(', 'fsck_mode': 'fsck.mode|fastboot|forcefsck',
                          'fsck_repair': 'fsck.repair|FSCKFIX|fsckfix', 'do_fsck': r'\bfsck\s+\$spinner',
                          'force': 'force=.*-f', 'fix_yes': 'fix=.*-y', 'fix_auto': 'fix=.*-[ap]'},
    'scripts/local-premount/resume': {'resume_var': r'\$\{?resume\b|\bRESUME\b', 'noresume': 'noresume',
                                     'sys_resume': '/sys/power/resume', 'exit': r'\bexit\b'},
    'scripts/init-bottom/ima.sh': {'ima_policy': 'ima/policy|ima_policy', 'rootmnt': 'rootmnt',
                                   'securityfs': 'securityfs', 'exit': r'\bexit\b'},
    'scripts/init-bottom/deepin-squashfs-verify.sh': {
        'squashfs': 'squashfs', 'live': r'\blive\b', 'rootmnt': 'rootmnt',
        'check_grub': 'grub.cfg', 'exit': r'\bexit\b'},
}
PATTERNS = {'elfverify': 'elfverify|elf-verify', 'securityfs': 'securityfs',
            'resume': r'(/bin/resume|/sbin/resume|/sys/power/resume)',
            'data': r'(/data\b|_dde_data)', 'recovery': 'ab-recovery|ab_recovery|Rootb',
            'loop': r'\blosetup\b', 'grub': r'grub\.cfg|grubenv'}


def inspect_initrd(data, labels=None):
    formats, files = members(data)
    result = {'formats': formats, 'files_or_links': len(files), 'scripts': {},
              'tools': {}, 'script_matches': {}, 'resume_configured': False,
              'resume_targets': [], 'run_order': {}, 'tool_aliases': {}}
    for path, patterns in CHECKS.items():
        if path in files:
            mode, content = files[path]
            result['scripts'][path] = {'sha256': sha256(content).hexdigest(),
                                       'regular': stat.S_ISREG(mode), 'executable': bool(mode & 0o111),
                                       'lines': markers(content, patterns)}
    for tool in ('losetup', 'blkid', 'mount', 'modprobe', 'fsck', 'fsck.ext4', 'run-init',
                 'busybox', 'resume', 'udevadm', 'e2fsck', 'switch_root'):
        for prefix in ('sbin/', 'bin/', 'usr/bin/', 'usr/sbin/'):
            path = prefix + tool
            if path in files:
                mode, content = files[path]
                result['tools'][path] = ('link' if stat.S_ISLNK(mode) else
                                         'executable' if mode & 0o111 and content else 'other')
                if content and stat.S_ISREG(mode) and content == files.get('usr/bin/busybox', (0, None))[1]:
                    result['tool_aliases'][path] = 'busybox'
    for path, (mode, content) in sorted(files.items()):
        if not stat.S_ISREG(mode) or len(content) > 512 * 1024:
            continue
        if path.startswith('conf/'):
            for target in re.findall(rb'(?m)^\s*RESUME=([^\s#]+)', content):
                value = target.strip(b'"' + bytes([39])).decode('ascii', 'replace')
                if value in ('none', 'auto', ''):
                    continue
                result['resume_configured'] = True
                known = (labels or {}).get(value.removeprefix('UUID=').lower(), 'other')
                result['resume_targets'].append('sdd7' if value == '/dev/sdd7' else known)
        if path in ('scripts/local-premount/ORDER', 'scripts/init-bottom/ORDER'):
            result['run_order'][path] = markers(content, {
                'resume': r'\bresume\b', 'squashfs_check': r'deepin-squashfs-verify', 'ima': r'ima\.sh'})
        if path != 'init' and not re.fullmatch(r'scripts/[-\w./]{1,90}', path, re.ASCII):
            continue
        hits = {k: v for k, v in markers(content, PATTERNS).items() if v}
        if hits and path in CHECKS:
            result['script_matches'][path] = hits
        elif hits:
            result.setdefault('other_script_matches', []).append(hits)
    return result
