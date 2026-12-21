"""Unprivileged UOS inventory for the Jammy-only study. Never approves an install."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys


# Reference sample, in MiB. Compare all starts and lengths, never infer a write target.
SIZES = (300, 1536, 25600, 25600, 398203, 19456, 16383)
MOUNTS = {1: ('/boot/efi', 'vfat'), 2: ('/boot', 'ext4'), 3: ('/', 'ext4'),
          5: ('/data', 'ext4'), 6: ('/recovery', 'ext4')}
RELEASE = '450dc7bf7ebefebc6227536e6da4d44517c6ccca7e86bb2bab2bc7983bc4eae5'


def reference():
    start = 1
    result = []
    for length in SIZES:
        result.append([start*2048, length*2048])
        start += length
    return result


def layout():
    mounts = {}
    for line in Path('/proc/self/mountinfo').read_bytes().decode('ascii', 'replace').splitlines():
        left, right = line.split(' - ', 1)
        fields = left.split()
        mounts.setdefault(fields[4], []).append((fields[2], fields[3], right.split()[0]))
    root, = mounts['/']
    if not re.fullmatch(r'[0-9]+:[0-9]+', root[0]):
        return False
    part = (Path('/sys/dev/block')/root[0]).resolve(strict=True)
    return matches_disk(part, mounts)


def compatible(parts, size):
    # GPT is checked separately against both on-disk copies before enrollment.
    if (len(parts) != 7 or size % 4096 or not 0 < size < (1 << 44)
            or parts[0][0] < 2048 or parts[4][1] <= 144 * 2048 * 1024):
        return False
    end = parts[0][0]
    for start, length in parts:
        if start != end or start % 2048 or length <= 0 or length % 2048:
            return False
        end += length
    return 6 * 4096 <= size - end * 512 <= 2 * 1024**2


def matches_disk(part, mounts):
    disk = part.parent
    if part.name != disk.name+'3' or not re.fullmatch('sd[a-z]', disk.name):
        return False
    def num(path):
        return int(path.read_text())
    if (num(disk/'removable') != 0 or
            any(num(disk/'queue'/key) != 4096 for key in ('logical_block_size','physical_block_size'))):
        return False
    rows = sorted(disk.glob(disk.name+'[0-9]*/partition'))
    if len(rows) != 7:
        return False
    parts = []
    for i, row in enumerate(rows, 1):
        node = row.parent
        parts.append([num(node/'start'), num(node/'size')])
        if num(row) != i or node.name != disk.name+str(i):
            return False
        dev = (node/'dev').read_text().strip()
        if i in MOUNTS:
            path, kind = MOUNTS[i]
            if mounts.get(path) != [(dev, '/', kind)]:
                return False
        elif any(item[0] == dev for group in mounts.values() for item in group):
            return False
    return compatible(parts, num(disk/'size')*512)


def report():
    dmi = Path('/sys/class/dmi/id')
    checks = {
        'board': lambda: (dmi/'board_name').read_text().strip() == 'SP1KVVM'
            and (dmi/'board_version').read_text().strip() == 'L1018',
        'firmware': lambda: (dmi/'bios_version').read_text().strip() == '1.00.71'
            and Path('/sys/firmware/efi').is_dir(),
        'uos_release': lambda: hashlib.sha256(Path('/etc/os-release').read_bytes()).hexdigest() == RELEASE,
        'kernel': lambda: os.uname().machine == 'aarch64' and os.uname().release == '5.4.96-arm64-desktop'
            and os.sysconf('SC_PAGE_SIZE') == 4096,
        'memory': lambda: int(re.search(r'^MemTotal:\s+(\d+) kB$', Path('/proc/meminfo').read_text(),
                                       re.M).group(1)) >= 15*1024**2,
        'seven_partitions_and_mounts': layout,
    }
    result = {}
    for key, read in checks.items():
        try:
            result[key] = 'match' if read() else 'different'
        except (AttributeError, OSError, KeyError, IndexError, ValueError, RuntimeError):
            result[key] = 'unknown'
    return {'target': '22.04 Independent', 'checks': result, 'write_allowed': False,
            'status': 'sample_match_only' if set(result.values()) == {'match'} else 'stop'}


if __name__ == '__main__':
    if len(sys.argv) != 1 or sys.platform != 'linux' or os.getuid() == 0 or os.geteuid() == 0:
        sys.exit('Run locally as a regular UOS user, without arguments.')
    data = report()
    print(json.dumps(data, sort_keys=True, indent=2))
    sys.exit(0 if data['status'] == 'sample_match_only' else 1)
