#!/usr/bin/python3 -ISB
"""Optional UOS home view on the already verified Shared filesystem."""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
from types import SimpleNamespace

PROGRAM = Path('/usr/local/bin/kuos')
BASE = Path('/usr/local/lib/kirin/shared.py')
RECORD = Path('/etc/kirin/uos-home.json')
TARGET = Path('/mnt/UOS-Home')
LINK = Path('/home/ubuntu/UOS Home')
UNIT = 'kirin-uos-home.service'
SERVICE = Path('/etc/systemd/system') / UNIT
WANT = SERVICE.parent / 'kirin-shared.service.wants' / UNIT


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def trusted(path, mode):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and path.resolve() == path and info.st_uid == info.st_gid == 0
            and stat.S_IMODE(info.st_mode) == mode and info.st_nlink == 1, 'untrusted program or record')
    return path.read_bytes()


def library(record):
    require(hashlib.sha256(trusted(BASE, 0o644)).hexdigest() == record['library'], 'Shared program changed')
    return SimpleNamespace(**runpy.run_path(str(BASE)))


def locate(s, cfg, record):
    s.source_dir(cfg, False)
    parent = s.OUTER/'home'
    info = s.protected_dir(parent, 0, 0o755)
    require(info.st_ino == record['parent'] and info.st_dev == s.OUTER.stat().st_dev, 'home parent')
    matches = [path for path in parent.iterdir() if path.lstat().st_ino == record['home']]
    require(len(matches) == 1 and re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*', matches[0].name),
            'missing enrolled UOS directory')
    path = matches[0]
    user = s.protected_dir(path, 1000, record.get('mode', 0o750))
    require(user.st_ino == record['home'] and user.st_dev == info.st_dev, 'changed UOS directory')
    return path


def check_views(s, dev, cfg, record):
    rows = s.data_rows(dev)
    require(len(rows) == 2 and s.flag(dev) == 0, 'unexpected Data mounts')
    for target, key, mode, pattern in (
            (s.PUBLIC, cfg['inode'], 0o700, r'/Shared'),
            (TARGET, record['home'], record.get('mode', 0o750), r'/home/[a-zA-Z0-9_][a-zA-Z0-9_.-]*')):
        hits = [row for row in rows if row[4] == str(target)]
        require(len(hits) == 1 and re.fullmatch(pattern, hits[0][3])
                and s.FLAGS | {'rw'} <= set(hits[0][5].split(',')), 'wrong bind mount')
        info = s.protected_dir(target, 1000, mode)
        require(info.st_dev == dev.stat().st_rdev and info.st_ino == key, 'unexpected directory')


def expose(s, dev, cfg, record, preview=False):
    s.published(dev, cfg)
    s.protected_dir(s.PRIVATE, 0, 0o700)
    s.protected_dir(s.OUTER, 0, 0o700)
    require(not s.OUTER.is_mount() and not any(s.OUTER.iterdir()), 'private mount busy')
    if not preview:
        s.protected_dir(TARGET, 0, 0o700)
        require(not TARGET.is_mount() and not any(TARGET.iterdir()), 'occupied UOS mount point')
    bound = False
    try:
        try:
            s.mount_outer(dev, True)
            source = locate(s, cfg, record)
            if not preview:
                s.run('mount', '-n', '-i', '--bind', str(source), str(TARGET))
                bound = True
        finally:
            if s.OUTER.is_mount():
                s.run('umount', '-n', str(s.OUTER))
        if preview:
            s.published(dev, cfg)
        else:
            check_views(s, dev, cfg, record)
    except BaseException:
        if bound and TARGET.is_mount() and TARGET.stat().st_dev == dev.stat().st_rdev:
            s.run('umount', '-n', str(TARGET))
        raise


def hide(s, dev, cfg, record):
    if TARGET.is_mount():
        check_views(s, dev, cfg, record)
        s.run('sync', '-f', str(TARGET))
        s.run('umount', '-n', str(TARGET))
    if s.data_rows(dev):
        s.published(dev, cfg)
    else:
        require(s.flag(dev) == 1, 'Data still writable without a Shared mount')


def operate(action):
    record = json.loads(trusted(RECORD, 0o600))
    s = library(record)
    with s.prepare():
        cfg = json.loads(trusted(s.CONFIG, 0o600))
        require(record['table'] == cfg['table'], 'changed layout')
        s.independent(cfg)
        dev = s.device(cfg)
        if action == 'open':
            expose(s, dev, cfg, record)
        elif action == 'close':
            hide(s, dev, cfg, record)
        elif action == 'check':
            check_views(s, dev, cfg, record)
        else:
            raise ValueError('unknown action')


def control(action):
    if action == 'status':
        enabled = WANT.is_symlink() and WANT.resolve() == SERVICE
        print('UOS Home:', 'on' if TARGET.is_mount() else 'off',
              '| autostart:', 'on' if enabled else 'off')
        return
    if os.getuid() != 0:
        require(action in ('on', 'off'), 'use kuos on, off or status')
        os.execv('/usr/bin/sudo', ['sudo', '--', str(PROGRAM), action])
    if action == 'off':
        # Refuse a busy mount before changing the unit state or startup policy.
        if TARGET.is_mount():
            operate('close')
        subprocess.run(['/usr/bin/systemctl', 'disable', '--now', UNIT], check=True)
        require(not TARGET.is_mount() and not WANT.is_symlink(), 'still enabled')
    elif action == 'on':
        subprocess.run(['/usr/bin/systemctl', 'start', UNIT], check=True)
        operate('check')
        subprocess.run(['/usr/bin/systemctl', 'enable', UNIT], check=True)
    else:
        return operate(action)
    control('status')


if __name__ == '__main__':
    try:
        require(len(sys.argv) <= 2, 'use kuos on, off or status')
        control(sys.argv[1] if len(sys.argv) == 2 else 'status')
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as err:
        if isinstance(err, subprocess.CalledProcessError) and err.cmd[0] == 'umount':
            sys.exit('UOS Home 未卸载。请关闭正在使用该目录的文件和终端，再执行 kuos off。')
        sys.exit('UOS Home 操作未完成。请用 kuos status 检查状态。')
