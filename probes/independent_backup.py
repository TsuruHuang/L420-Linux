"""Silent read-only checks for the eight-partition Maintenance RAM session.

The pinned controller supplies expected in the same isolated Python process.
Never run a disk installer, change block flags, mount, or repair filesystems here.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import uuid


def _require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def _run(*argv, timeout=90):
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=timeout, env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'})
    _require(result.returncode == 0, 'read-only check failed')
    return result.stdout


def _mains():
    # The internal battery also reports online=1 on this laptop.
    _require(any((p.parent/'type').read_text().strip() == 'Mains' and p.read_text().strip() == '1'
                 for p in Path('/sys/class/power_supply').glob('*/online')), 'AC power required')


def _maintenance():
    flags = Path('/proc/cmdline').read_text().split()
    _require(os.getuid() == 0 and os.uname().release == '5.4.96-arm64-desktop'
             and {'kirin_data_check', 'kirin_jammy_login', 'noresume'} <= set(flags)
             and not {'kirin_partition', 'kirin_daily', 'kirin_recovery'}.intersection(flags)
             and not any(f.startswith(('resume=', 'resume_offset=')) for f in flags), 'maintenance only')
    for target in ('/', '/home/ubuntu'):
        _require(_run('/usr/bin/findmnt', '-nro', 'FSTYPE', '-T', target).strip() == b'overlay', 'not RAM')
    _mains()
    _require(len(Path('/proc/swaps').read_text().splitlines()) == 1 and
             Path('/sys/power/resume').read_text().strip() == '0:0', 'swap or resume active')
    cfg = json.loads(Path('/run/initramfs/etc/kirin/preview.json').read_bytes())
    _require(cfg['disk'] == 'sdd' and cfg['parts'] == expected['parts'] and len(cfg['parts']) == 8
             and cfg['parts'][7][1] * 512 == ((48 << 30) if expected.get('profile') == 'compact-r1'
                                              else (96 << 30)), 'maintenance layout')
    return cfg


def _idle(parts):
    disk = Path('/sys/class/block/sdd')
    _require(int((disk/'queue/logical_block_size').read_text()) == 4096 and
             int((disk/'size').read_text()) * 512 == 510740398080, 'disk size')
    nodes = [disk, *sorted(disk.glob('sdd[0-9]*'))]
    _require(len(nodes) == 9, 'partition count')
    numbers = set()
    for i, node in enumerate(nodes):
        _require((node/'ro').read_text().strip() == '1' and not any((node/'holders').iterdir()),
                 'unprotected or busy')
        if i:
            _require(node.name == 'sdd' + str(i) and node.resolve().parent == disk.resolve()
                     and [int((node/k).read_text()) for k in ('start', 'size')] == parts[i-1],
                     'kernel geometry')
        number = (node/'dev').read_text().strip()
        dev = (Path('/dev')/node.name).lstat()
        _require(stat.S_ISBLK(dev.st_mode) and number == f'{os.major(dev.st_rdev)}:{os.minor(dev.st_rdev)}'
                 and number not in numbers, 'device node')
        numbers.add(number)
    seen = False
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            lines = (proc/'mountinfo').read_text(errors='surrogateescape').splitlines()
        except (FileNotFoundError, ProcessLookupError):
            continue
        seen |= proc.name == '1' and bool(lines)
        _require(not any(line.split()[2] in numbers for line in lines), 'mounted partition')
    _require(seen and not any(p.name.startswith('sdd') for p in Path('/sys/fs/ext4').iterdir()),
             'cannot establish offline state')


def _table():
    with open('/dev/sdd', 'rb', buffering=0) as disk:
        head = disk.read(6*4096)
        disk.seek(-5*4096, 2)
        tail = disk.read(5*4096)
    _require(len(head) == 6*4096 and len(tail) == 5*4096
             and hashlib.sha256(head+tail).hexdigest() == expected['table'], 'GPT mismatch')


def _ext4(page, identity, sectors):
    sb = page[1024:2048]
    _require(len(sb) == 1024 and sb[56:58] == b'\x53\xef'
             and str(uuid.UUID(bytes=sb[104:120])) == identity
             and struct.unpack_from('<H', sb, 58)[0] == 1
             and not struct.unpack_from('<I', sb, 96)[0] & 4
             and all(struct.unpack_from('<I', sb, offset)[0] == 0 for offset in (232, 336, 404))
             and struct.unpack_from('<I', sb, 24)[0] == 2
             and struct.unpack_from('<I', sb, 4)[0] * 4096 == sectors * 512,
             'volume identity, size or filesystem state')


def offline():
    cfg = _maintenance()
    _idle(cfg['parts'])
    _table()
    with open('/dev/sdd7', 'rb', buffering=0) as source:
        page = source.read(4096)
    _require(len(page) == 4096 and page[-10:] == b'SWAPSPACE2'
             and str(uuid.UUID(bytes=page[1036:1052])) == cfg['swap'], 'swap identity')
    _require(expected['volume'] not in (cfg['data'], cfg['swap']), 'volume conflict')
    for n, identity in ((5, cfg['data']), (8, expected['volume'])):
        with open('/dev/sdd'+str(n), 'rb', buffering=0) as source:
            _ext4(source.read(4096), identity, cfg['parts'][n-1][1])


def preflight():
    offline()
    boot = expected['boot']
    _require({'/kirin-check8.gz', '/kirin-partition.gz'} <= set(boot), 'missing boot assets')
    if expected.get('profile') == 'compact-r1':
        layers = ['partition','check8','station8']
        if expected.get('daily_retired') is True:
            _require(not any(name.startswith('/kirin-daily') for name in boot), 'obsolete Daily layer')
        else:
            layers.append('daily8')
        _require({'/kirin-'+s+'-r1.gz' for s in layers} <= set(boot),
                 'missing resized layout assets')
    for name, digest in boot.items():
        _require((name == '/grub/custom.cfg' or re.fullmatch(r'/kirin-[a-z0-9-]{1,64}\.gz', name))
                 and re.fullmatch('[a-f0-9]{64}', digest), 'invalid boot record')
    _run('/usr/sbin/e2fsck', '-fn', '/dev/sdd8', timeout=1800)
    offline()
    _require(_run('/usr/sbin/debugfs', '-R', 'cat /etc/kirin/partition-v1', '/dev/sdd8')
             == b'jammy-independent-1\n', 'installation marker')
    for name, digest in boot.items():
        data = _run('/usr/sbin/debugfs', '-R', 'cat ' + name, '/dev/sdd2')
        _require(data and hashlib.sha256(data).hexdigest() == digest, 'boot asset mismatch')
        del data
    offline()
