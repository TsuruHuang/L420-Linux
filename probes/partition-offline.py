"""Run with python3 -ISB only from the RAM maintenance session. No repair or mount."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys

base = Path('/run/initramfs')
disk = Path('/sys/class/block/sdd')
data = Path('/dev/sdd5')


def check(ok, reason):
    if not ok:
        raise SystemExit(reason)


def offline():
    check(os.getuid() == 0 and os.uname().release == '5.4.96-arm64-desktop', 'wrong environment')
    flags = Path('/proc/cmdline').read_text().split()
    check('kirin_data_check' in flags and 'kirin_daily' not in flags and
          'kirin_jammy_login' in flags and len(sys.argv) == 2, 'maintenance only')
    check(any(f.read_text().strip() == '1' for f in Path('/sys/class/power_supply').glob('*/online')),
          'connect power')
    check(not Path('/dev/sdd8').exists() and int((disk/'queue/logical_block_size').read_text()) == 4096
          and int((disk/'size').read_text())*512 == 510740398080, 'disk layout')
    for suffix in ('','1','2','3','4','5','6','7'):
        node = disk.with_name('sdd'+suffix)
        check((node/'ro').read_text().strip() == '1' and not any((node/'holders').iterdir()), 'disk busy')
    check(not Path('/sys/fs/ext4/sdd5').exists(), 'Data still mounted')
    number = disk.with_name('sdd5').joinpath('dev').read_text().strip()
    for mountinfo in Path('/proc').glob('[0-9]*/mountinfo'):
        try:
            lines = mountinfo.read_text().splitlines()
        except (FileNotFoundError, ProcessLookupError):
            continue
        check(not any(row.split()[2] == number for row in lines), 'Data in use')
    with open('/dev/sdd','rb',buffering=0) as f:
        front = f.read(24576)
        f.seek(510740398080-20480)
        tail = f.read(20480)
    check(hashlib.sha256(front+tail).hexdigest() == sys.argv[1], 'GPT mismatch')
    guard = runpy.run_path(str(base/'layout.py'))
    cfg = json.loads((base/'etc/kirin/preview.json').read_bytes())
    check(cfg['disk'] == 'sdd' and len(cfg['parts']) == 7 and guard['check_layout'](cfg) == data, 'state')
    with data.open('rb',buffering=0) as src:
        sb = src.read(4096)[1024:2048]
    check(struct.unpack_from('<I',sb,24)[0] == 2 and struct.unpack_from('<I',sb,336)[0] == 0 and
          struct.unpack_from('<I',sb,4)[0]*4096 == cfg['parts'][4][1]*512 and
          struct.unpack_from('<I',sb,404)[0] == 0, 'Data size or errors')


if __name__ == '__main__':
    offline()
    result = subprocess.run(['/usr/sbin/e2fsck','-fn',str(data)], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800)
    check(result.returncode == 0, 'read-only e2fsck failed: '+str(result.returncode))
    offline()
    print('PASS offline Data check only. Not a backup or a shrink authorization.')
