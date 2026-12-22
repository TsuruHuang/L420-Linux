#!/usr/bin/python3 -ISB
"""Opt in to the factory install's two scoped views of UOS Data."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace


LIB = Path('/usr/local/lib/kirin')
ENROLLMENT = Path('/etc/kirin/sharing-enrollment.json')
SHARED_UNIT = 'kirin-shared.service'
SHARED_WANT = Path('/etc/systemd/system/multi-user.target.wants') / SHARED_UNIT
SHARED_LINK = Path('/home/ubuntu/Shared')
DATA_LINK = Path('/data/Shared')


def load(name):
    return SimpleNamespace(**runpy.run_path(str(LIB / name)))


def write_record(path, record):
    # Publish the complete record without replacing an existing file.
    with tempfile.NamedTemporaryFile(dir=path.parent) as out:
        out.write(json.dumps(record, sort_keys=True).encode())
        out.flush()
        os.fsync(out.fileno())
        os.link(out.name, path)


def shortcut(path, target, s, *, create=False):
    if os.path.lexists(path):
        s.check(path.is_symlink() and os.readlink(path) == str(target), 'An Ubuntu shortcut path is already in use')
    elif create:
        s.run('runuser', '-u', 'ubuntu', '--', 'ln', '-sT', str(target), str(path))


def enroll_shared(s, h, cfg):
    with s.prepare():
        s.independent(cfg)
        dev = s.device(cfg)
        s.idle_data(dev, cfg)
        s.protected_dir(s.OUTER.parent, 0, 0o700)
        s.OUTER.mkdir(mode=0o700, exist_ok=True)
        s.protected_dir(s.OUTER, 0, 0o700)
        s.check(not s.OUTER.is_mount() and not any(s.OUTER.iterdir()), 'Private mount in use')
        try:
            s.mount_outer(dev, False)
            cfg['anchor'] = s.protected_dir(s.OUTER/'root', 0, 0o700).st_ino
            shared = s.OUTER/'Shared'
            create = not os.path.lexists(shared)
            if not create:
                cfg['inode'] = s.protected_dir(shared, 1000, 0o700).st_ino
                s.source_dir(cfg, False)
        finally:
            if s.OUTER.is_mount():
                s.run('umount', '-n', str(s.OUTER))
        if create:
            s.attach(dev, cfg, create=True, publish=False)
        write_record(s.CONFIG, cfg)
        h.trusted(s.CONFIG, 0o600)


def enable_shared(s, h, cfg):
    s.protected_dir(SHARED_LINK.parent, 1000)
    shortcut(SHARED_LINK, s.PUBLIC, s)
    if not os.path.lexists(s.CONFIG):
        s.protected_dir(s.PUBLIC.parent, 0)
        s.PUBLIC.mkdir(mode=0o700, exist_ok=True)
        s.protected_dir(s.PUBLIC, 0, 0o700)
        s.check(not s.PUBLIC.is_mount() and not any(s.PUBLIC.iterdir()), 'The Ubuntu Shared mount point is in use')
        enroll_shared(s, h, dict(cfg))
    saved = json.loads(h.trusted(s.CONFIG, 0o600))
    s.check(all(saved.get(key) == value for key, value in cfg.items()), 'Shared is enrolled on a different disk')
    s.run('systemctl', 'start', SHARED_UNIT)
    if h.TARGET.is_mount():
        h.operate('check')
    else:
        s.main('status')
    shortcut(SHARED_LINK, s.PUBLIC, s, create=True)
    s.run('systemctl', 'enable', SHARED_UNIT)


def find_home(s):
    parent = s.OUTER/'home'
    parent_info = s.protected_dir(parent, 0, 0o755)
    matches = []
    for path in parent.iterdir():
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode) and info.st_uid == info.st_gid == 1000:
            matches.append(path)
    s.check(len(matches) == 1, 'UOS needs one unambiguous home directory with UID and GID 1000')
    path, = matches
    info = s.protected_dir(path, 1000)
    mode = stat.S_IMODE(info.st_mode)
    s.check(re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*', path.name) and
            mode in (0o700, 0o750) and info.st_dev == parent_info.st_dev == s.OUTER.stat().st_dev,
            'UOS home permissions or layout do not match')
    return path, dict(parent=parent_info.st_ino, home=info.st_ino, mode=mode)


def enroll_home(s, h):
    with s.prepare():
        cfg = json.loads(h.trusted(s.CONFIG, 0o600))
        dev = s.device(cfg)
        s.independent(cfg)
        s.published(dev, cfg)
        s.protected_dir(s.OUTER, 0, 0o700)
        s.check(not s.OUTER.is_mount() and not any(s.OUTER.iterdir()), 'Private mount in use')
        try:
            s.mount_outer(dev, True)
            path, record = find_home(s)
            s.source_dir(cfg, False)
            link = path/'Shared'
            if not os.path.lexists(link):
                link.symlink_to(DATA_LINK)
                os.lchown(link, 1000, 1000)
                s.run('sync', '-f', str(path))
        finally:
            if s.OUTER.is_mount():
                s.run('umount', '-n', str(s.OUTER))
        record.update(table=cfg['table'], library=hashlib.sha256(h.trusted(h.BASE, 0o644)).hexdigest())
        write_record(h.RECORD, record)


def enable_home(s, h, cfg):
    s.protected_dir(h.LINK.parent, 1000)
    shortcut(h.LINK, h.TARGET, s)
    if os.path.lexists(DATA_LINK.parent):
        parent = s.protected_dir(DATA_LINK.parent, 0)
        s.check(parent.st_mode & 0o001 and not DATA_LINK.parent.is_mount(),
                'The Ubuntu /data directory is already mounted or inaccessible')
    if os.path.lexists(DATA_LINK):
        s.check(DATA_LINK.is_symlink() and os.readlink(DATA_LINK) == str(s.PUBLIC),
                'The Ubuntu /data/Shared path is already in use')
    keep_shared = s.PUBLIC.is_mount() or SHARED_WANT.is_symlink()
    try:
        enable_shared(s, h, cfg)
        if not os.path.lexists(h.RECORD):
            s.protected_dir(h.TARGET.parent, 0)
            h.TARGET.mkdir(mode=0o700, exist_ok=True)
            s.protected_dir(h.TARGET, 0, 0o700)
            enroll_home(s, h)
        if not os.path.lexists(DATA_LINK):
            if not DATA_LINK.parent.exists():
                DATA_LINK.parent.mkdir(mode=0o700)
                DATA_LINK.parent.chmod(0o755)
            DATA_LINK.symlink_to(s.PUBLIC)
        h.control('on')
        shortcut(h.LINK, h.TARGET, s, create=True)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        if not keep_shared and s.PUBLIC.is_mount() and not h.TARGET.is_mount():
            disable_shared(s, h)
        raise


def disable_shared(s, h):
    home_was_open = h.TARGET.is_mount()
    if home_was_open:
        h.operate('close')
        s.run('systemctl', 'stop', h.UNIT)
    try:
        if s.PUBLIC.is_mount():
            s.main('close')
    except (OSError, RuntimeError, subprocess.SubprocessError):
        if home_was_open and s.PUBLIC.is_mount():
            s.run('systemctl', 'start', h.UNIT)
        raise
    s.run('systemctl', 'disable', '--now', h.UNIT, SHARED_UNIT)


def shared_status(s):
    print('Shared:', 'on' if s.PUBLIC.is_mount() else 'off',
          '| autostart:', 'on' if SHARED_WANT.is_symlink() else 'off')


def main():
    name = Path(sys.argv[0]).name
    action = sys.argv[1] if len(sys.argv) == 2 else 'status'
    is_home = name == 'kuos'
    if len(sys.argv) > 2 or action not in ('on', 'off', 'status', 'open', 'close', 'check'):
        raise ValueError(f'Usage: {name} [on|off|status]')
    h = load('uos_home.py')
    if action in ('open', 'close', 'check'):
        if not is_home or os.geteuid() != 0:
            raise ValueError(f'Usage: {name} [on|off|status]')
        return h.operate(action)
    s = load('shared.py')
    if action == 'status':
        return h.control('status') if is_home else shared_status(s)
    if os.geteuid() != 0:
        command = '/usr/local/bin/' + ('kuos' if is_home else 'kshare')
        os.execv('/usr/bin/sudo', ['sudo', '--', command, action])
    cfg = json.loads(h.trusted(ENROLLMENT, 0o600))
    ready = Path('/etc/kirin/factory-ready')
    mode = stat.S_IMODE(ready.lstat().st_mode)
    s.check(mode in (0o600, 0o644) and h.trusted(ready, mode) == cfg['volume'].encode(),
            'This is not the enrolled Ubuntu desktop')
    with s.prepare():
        s.independent(cfg)
        s.device(cfg)
        lock = (s.PRIVATE/'control.lock').open('a')
    with lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action == 'on':
            if is_home:
                enable_home(s, h, cfg)
            else:
                enable_shared(s, h, cfg)
                shared_status(s)
        elif is_home:
            h.control('off')
        else:
            disable_shared(s, h)
            shared_status(s)


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        if error.cmd[0] == 'umount':
            sys.exit('目录仍在使用。关闭其中的文件和终端后重试。')
        sys.exit(f'操作未完成（{Path(error.cmd[0]).name}）。可用 kshare status 和 kuos status 查看当前状态。')
    except (BlockingIOError, FileNotFoundError):
        sys.exit('共享操作正在进行，或者共享所需的文件或目录缺失。')
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
