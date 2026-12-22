"""L420D Independent: read one metadata page from each data volume, no mounting."""
import json
import os
from pathlib import Path
import stat
import struct


def check(ok):
    if not ok:
        raise ValueError('unexpected enrollment or filesystem format')


def summary(number, raw, size):
    def u32(pos):
        return struct.unpack_from('<I', raw, pos)[0]

    def u16(pos):
        return struct.unpack_from('<H', raw, pos)[0]

    check(len(raw) == 4096)
    if number == 1:
        check(raw[82:90] == b'FAT32   ' and raw[510:512] == b'\x55\xaa')
        check(u16(11)*u32(32) <= size and raw[13] > 0)
        return dict(sector=u16(11), sectors_per_cluster=raw[13], sectors=u32(32),
                    reserved_sectors=u16(14), tables=raw[16], sectors_per_table=u32(36),
                    clusters=(u32(32)-u16(14)-raw[16]*u32(36))//raw[13])
    raw = raw[1024:2048]
    check(u16(56) == 0xef53 and u32(24) == 2 and u32(336) == u32(340) == 0
          and u32(4)*4096 <= size and u32(8) < u32(4))
    return dict(block=4096, blocks=u32(4), reserved=u32(8), inodes=u32(0),
                errors=u32(404), resize_inode=bool(u32(92) & 16),
                bigalloc=bool(u32(100) & 512), self_consistent_size=u32(4)*4096 == size)


def main():
    check(os.getuid() == 0 and 'kirin_partition' in Path('/proc/cmdline').read_text().split()
          and Path('/etc/kirin/partition-v1').read_text().strip() == 'jammy-independent-1')
    cfg = json.loads(Path('/run/initramfs/etc/kirin/preview.json').read_bytes())
    check(cfg['disk'] == 'sdd' and len(cfg['parts']) == 8 and not Path('/sys/class/block/sdd9').exists())
    check(Path('/sys/power/resume').read_text().strip() == '0:0'
          and len(Path('/proc/swaps').read_text().splitlines()) == 1)
    result = {}
    for n, p in enumerate(cfg['parts'], 1):
        node = Path('/sys/class/block/sdd') / ('sdd'+str(n))
        dev = Path('/dev')/node.name
        s = dev.lstat()
        check(stat.S_ISBLK(s.st_mode) and (node/'dev').read_text().strip()
              == f'{os.major(s.st_rdev)}:{os.minor(s.st_rdev)}'
              and [int((node/k).read_text()) for k in ('start','size')] == p
              and int((node/'ro').read_text()) == int(n not in (5, 8)))
        if n == 7:
            continue
        with dev.open('rb', buffering=0) as f:
            info = summary(n, f.read(4096), p[1]*512)
        if n in (5, 8):
            path = '/mnt/Shared' if n == 5 else '/'
            check(os.stat(path).st_dev == s.st_rdev)
            fs = os.statvfs(path)
            info.update(available=fs.f_bavail, free=fs.f_bfree, usable=fs.f_blocks,
                        kernel_reserved=int((Path('/sys/fs/ext4')/node.name/'reserved_clusters').read_text()))
            check(fs.f_frsize == 4096 and not info['bigalloc']
                  and fs.f_bfree-fs.f_bavail == info['reserved']+info['kernel_reserved'])
        result[n] = info
    print('VOLUME', json.dumps(result, separators=(',', ':')))


if __name__ == '__main__':
    main()
