"""Expose only the enrolled Shared directory, on the Independent desktop."""
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import time
import uuid


CONFIG = Path('/etc/kirin/shared.json')
PRIVATE = Path('/run/kirin-data')
OUTER = PRIVATE / 'volume'
PUBLIC = Path('/mnt/Shared')
NAMES = ('Documents', 'Projects', 'Downloads', 'Pictures', 'Videos')
FLAGS = {'nodev', 'nosuid', 'noexec', 'noatime'}


def check(ok, error):
    if not ok:
        raise RuntimeError(error)


def run(*args):
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=60).stdout.strip()


def protected_dir(path, uid, mode=None):
    s = path.lstat()
    check(stat.S_ISDIR(s.st_mode) and path.resolve() == path and s.st_uid == s.st_gid == uid
          and not s.st_mode & 0o022 and (mode is None or stat.S_IMODE(s.st_mode) == mode),
          'unexpected directory or permissions')
    return s


def session(flags, swaps, resume, swap, identity):
    check({'kirin_partition', 'noresume'} <= set(flags)
          and not any(f.startswith(('resume=', 'resume_offset=', 'systemd.force-hibernate')) for f in flags)
          and len(swaps.splitlines()) == 1 and resume.strip() == '0:0', 'resume or swap enabled')
    check(len(swap) == 4096 and swap[-10:] == b'SWAPSPACE2'
          and swap[1036:1052] == uuid.UUID(identity).bytes, 'swap changed or hibernated')


def filesystem(sb, identity, size):
    check(len(sb) == 1024 and sb[56:60] == b'\x53\xef\x01\x00'
          and sb[104:120] == uuid.UUID(identity).bytes, 'unclean or unknown Data')
    def word(offset):
        return struct.unpack_from('<I', sb, offset)[0]
    check(not word(96) & 4 and not any(word(i) for i in (232, 336, 404))
          and word(24) == 2 and word(4) * 4096 == size, 'Data needs offline inspection')


def data_rows(dev):
    number = dev.stat().st_rdev
    label = f'{os.major(number)}:{os.minor(number)}'
    return [row.split() for row in Path('/proc/self/mountinfo').read_text(errors='surrogateescape').splitlines()
            if row.split()[2] == label]


def device(cfg):
    name = cfg['disk']
    check(name == 'sdd' and len(cfg['parts']) == 8 and os.geteuid() == 0, 'wrong machine')
    root = Path('/sys/class/block') / name
    disk = Path('/dev') / name
    check(int((root/'queue/logical_block_size').read_text()) == 4096 and
          int((root/'size').read_text()) == cfg['sectors'] and len(list(root.glob(name+'[0-9]*'))) == 8,
          'unexpected disk')
    with disk.open('rb', buffering=0) as f:
        head = f.read(6*4096)
        f.seek(-5*4096, 2)
        check(hashlib.sha256(head+f.read(5*4096)).hexdigest() == cfg['table'], 'partition table changed')
    for i, part in enumerate(cfg['parts'], 1):
        node = root / (name + str(i))
        path = disk.with_name(node.name)
        s = path.lstat()
        check(stat.S_ISBLK(s.st_mode) and node.resolve().parent == root.resolve()
              and (node/'dev').read_text().strip() == f'{os.major(s.st_rdev)}:{os.minor(s.st_rdev)}'
              and [int((node/key).read_text()) for key in ('start', 'size')] == part,
              'partition changed')
        if i != 5 and i != 8:
            check(int((node/'ro').read_text()) == 1, 'unprotected factory partition')
    with disk.with_name(name+'7').open('rb', buffering=0) as f:
        session(Path('/proc/cmdline').read_text().split(), Path('/proc/swaps').read_text(),
                Path('/sys/power/resume').read_text(), f.read(4096), cfg['swap'])
    return disk.with_name(name+'5')


def independent(cfg):
    check(Path('/etc/kirin/partition-v1').read_bytes() == b'jammy-independent-1\n'
          and run('findmnt', '-nro', 'SOURCE,FSTYPE', '-M', '/') == '/dev/sdd8 ext4'
          and run('findmnt', '-nro', 'FSTYPE', '-M', '/run') == 'tmpfs'
          and run('id', '-u', 'ubuntu') == run('id', '-g', 'ubuntu') == '1000', 'not Independent')
    current = json.loads(Path('/run/initramfs/etc/kirin/preview.json').read_bytes())
    check(all(cfg[k] == current[k] for k in ('disk', 'parts', 'volume', 'swap')), 'wrong enrollment')
    with Path('/dev/sdd8').open('rb', buffering=0) as f:
        check(f.read(4096)[1128:1144] == uuid.UUID(cfg['volume']).bytes, 'root identity')
    check(Path('/proc/self/ns/mnt').stat().st_ino == Path('/proc/1/ns/mnt').stat().st_ino,
          'private mount namespace')


def flag(dev):
    return int((Path('/sys/class/block')/dev.name/'ro').read_text())


def release(dev):
    check(not data_rows(dev), 'Data still mounted')
    for _ in range(30):
        if not (Path('/sys/fs/ext4')/dev.name).exists():
            break
        time.sleep(0.1)
    else:
        raise RuntimeError('Data still in use, no forced detach')
    run('blockdev', '--setro', str(dev))
    check(flag(dev) == 1, 'could not protect Data')


def idle_data(dev, cfg):
    check(not data_rows(dev) and flag(dev) == 1 and not (Path('/sys/fs/ext4')/dev.name).exists()
          and not any((Path('/sys/class/block')/dev.name/'holders').iterdir()), 'Data already in use')
    with dev.open('rb', buffering=0) as f:
        filesystem(f.read(4096)[1024:2048], cfg['data'], cfg['parts'][4][1]*512)


def source_dir(cfg, create):
    check(protected_dir(OUTER/'root', 0, 0o700).st_ino == cfg['anchor'], 'Data anchor changed')
    path = OUTER/'Shared'
    if create:
        check(not os.path.lexists(path), 'Shared already exists')
        return path
    info = protected_dir(path, 1000, 0o700)
    check(info.st_ino == cfg['inode'] and info.st_dev == OUTER.stat().st_dev, 'Shared replaced')
    return path


def mount_outer(dev, writable):
    options = ('rw,errors=remount-ro,' if writable else 'ro,noload,') + ','.join(sorted(FLAGS))
    run('mount', '-n', '-i', '-t', 'ext4', '-o', options, str(dev), str(OUTER))
    check(OUTER.stat().st_dev == dev.stat().st_rdev and
          bool(os.statvfs(OUTER).f_flag & os.ST_RDONLY) != writable, 'unexpected Data mount')


def published(dev, cfg):
    rows = data_rows(dev)
    check(len(rows) == 1 and rows[0][3:5] == ['/Shared', str(PUBLIC)]
          and FLAGS | {'rw'} <= set(rows[0][5].split(','))
          and protected_dir(PUBLIC, 1000, 0o700).st_ino == cfg['inode']
          and flag(dev) == 0, 'unexpected shared mount')


def attach(dev, cfg, create=False, preview=False, provision=None, *, publish=True):
    idle_data(dev, cfg)
    protected_dir(PUBLIC.parent, 0)
    protected_dir(PUBLIC, 0, 0o700)
    check(not PUBLIC.is_mount() and not any(PUBLIC.iterdir()), 'occupied destination')
    OUTER.mkdir(mode=0o700, exist_ok=True)
    protected_dir(OUTER, 0, 0o700)
    check(not OUTER.is_mount() and not any(OUTER.iterdir()), 'occupied mount point')
    try:
        mount_outer(dev, False)
        source_dir(cfg, create)
        if create and provision:
            provision(False)
    finally:
        if OUTER.is_mount():
            run('umount', '-n', str(OUTER))
    if preview:
        return
    check(not data_rows(dev) and not (Path('/sys/fs/ext4')/dev.name).exists(), 'Data in use')
    try:
        run('blockdev', '--setrw', str(dev))
        check(flag(dev) == 0, 'could not open Data')
        mount_outer(dev, True)
        path = source_dir(cfg, create)
        if create:
            path.mkdir(mode=0o700)
            os.chown(path, 1000, 1000)
            for name in NAMES:
                (path/name).mkdir(mode=0o700)
                os.chown(path/name, 1000, 1000)
            cfg['inode'] = path.lstat().st_ino
            source_dir(cfg, False)
            if provision:
                provision(True)
            run('sync', '-f', str(path))
        if publish:
            run('mount', '-n', '-i', '--bind', str(path), str(PUBLIC))
        run('umount', '-n', str(OUTER))
        if publish:
            published(dev, cfg)
    except BaseException:
        for target in (PUBLIC, OUTER):
            if target.is_mount() and target.stat().st_dev == dev.stat().st_rdev:
                run('umount', '-n', str(target))
        release(dev)
        raise
    if not publish:
        release(dev)


def detach(dev, cfg):
    if data_rows(dev):
        published(dev, cfg)
        run('sync', '-f', str(PUBLIC))
        run('umount', '-n', str(PUBLIC))
    release(dev)


def prepare():
    import fcntl
    os.chdir('/')
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C')
    os.umask(0o077)
    protected_dir(PRIVATE.parent, 0)
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    protected_dir(PRIVATE, 0, 0o700)
    lock = (PRIVATE/'lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return lock


def main(action):
    with prepare():
        s = CONFIG.lstat()
        check(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and stat.S_IMODE(s.st_mode) == 0o600,
              'unsafe config')
        cfg = json.loads(CONFIG.read_bytes())
        independent(cfg)
        dev = device(cfg)
        if action == 'open':
            attach(dev, cfg)
        elif action == 'close':
            detach(dev, cfg)
        elif action == 'status':
            published(dev, cfg)
        else:
            raise ValueError('unknown action')


if __name__ == '__main__':
    main(*sys.argv[1:])
