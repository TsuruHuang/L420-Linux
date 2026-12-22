"""One-time creation only. Combined with shared.py by the pinned controller."""
PROGRAM = Path('/usr/local/lib/kirin/shared.py')
UNIT = Path('/etc/systemd/system/kirin-shared.service')
WANT = UNIT.parent/'multi-user.target.wants'/UNIT.name
LINK = Path('/home/ubuntu/Shared')


def uos_shortcut(write):
    home = OUTER/'home'
    check(home.resolve() == home and home.is_dir() and home.stat().st_dev == OUTER.stat().st_dev,
          'unexpected UOS home base')
    users = [p for p in home.iterdir() if stat.S_ISDIR(p.lstat().st_mode)
             and p.lstat().st_uid == p.lstat().st_gid == 1000]
    check(len(users) == 1 and users[0].stat().st_dev == home.stat().st_dev, 'ambiguous UOS user')
    link = users[0]/'Shared'
    check(not os.path.lexists(link), 'existing UOS shortcut or files')
    for parent in (OUTER, home, users[0]):
        s = parent.stat()
        search = 0o100 if s.st_uid == 1000 else 0o010 if s.st_gid == 1000 else 0o001
        check(s.st_mode & search, 'UOS user cannot traverse Data')
    if write:
        os.symlink('/data/Shared', link)
        os.lchown(link, 1000, 1000)
        check(os.readlink(link) == '/data/Shared', 'UOS shortcut')
        target = OUTER/'Shared'
        for name in NAMES:
            protected_dir(target/name, 1000, 0o700)
        print('SHARED-UOS-LINK-OK', flush=True)


def finish_file(path, data, mode):
    with path.open('xb') as out:
        out.write(data)
        out.flush()
        os.fchmod(out.fileno(), mode)
        os.fsync(out.fileno())
    check(path.read_bytes() == data, 'file verification failed')


def targets():
    for path in (PROGRAM, UNIT, WANT, LINK, PUBLIC, CONFIG):
        check(not os.path.lexists(path), 'target exists: '+str(path))
        protected_dir(path.parent, 1000 if path == LINK else 0)
    check(run('systemctl', 'show', '-p', 'LoadState', '--value', UNIT.name) == 'not-found',
          'service name occupied')
    check(any(p.read_text().strip() == '1' for p in Path('/sys/class/power_supply').glob('*/online')),
          'connect AC')


def setup(cfg, program, unit, apply):
    with prepare():
        independent(cfg)
        dev = device(cfg)
        targets()
        check(flag(dev) == 1 and not data_rows(dev), 'Data in use')
        # Preflight uses a transient destination in /run. No persistent writes.
        global PUBLIC
        real = PUBLIC
        PUBLIC = PRIVATE/'preview'
        PUBLIC.mkdir(mode=0o700)
        try:
            attach(dev, cfg, create=True, preview=True, provision=uos_shortcut)
        finally:
            PUBLIC.rmdir()
            PUBLIC = real
        print('SHARED-PREFLIGHT-OK', flush=True)
        if not apply:
            return
        targets()
        PUBLIC.mkdir(mode=0o700)
        created = {}
        try:
            for path, payload in ((PROGRAM, program), (UNIT, unit)):
                finish_file(path, payload, 0o644)
                created[path] = payload
            run('systemctl', 'daemon-reload')
            check(run('systemctl', 'show', '-p', 'LoadState', '--value', UNIT.name) == 'loaded'
                  and run('systemctl', 'show', '-p', 'FragmentPath', '--value', UNIT.name) == str(UNIT),
                  'service definition not loaded')
            attach(dev, cfg, create=True, provision=uos_shortcut)
            try:
                finish_file(CONFIG, json.dumps(cfg, sort_keys=True).encode(), 0o600)
            finally:
                detach(dev, cfg)
        except BaseException:
            # Never remove user content, an existing config, or a busy mount.
            if not os.path.lexists(CONFIG) and not data_rows(dev) and flag(dev) == 1:
                for path, data in created.items():
                    if path.read_bytes() == data:
                        path.unlink()
                PUBLIC.rmdir()
                run('systemctl', 'daemon-reload')
            raise
    run('systemctl', 'start', UNIT.name)
    try:
        published(dev, cfg)
        check(run('systemctl', 'is-active', UNIT.name) == 'active', 'not active')
        os.symlink(PUBLIC, LINK)
        os.lchown(LINK, 1000, 1000)
        check(LINK.resolve(strict=True) == PUBLIC, 'Ubuntu shortcut')
        run('systemctl', 'enable', UNIT.name)
        check(WANT.is_symlink() and WANT.resolve() == UNIT, 'startup link')
        published(dev, cfg)
    except BaseException:
        if WANT.is_symlink() and WANT.resolve() == UNIT:
            run('systemctl', 'disable', UNIT.name)
        run('systemctl', 'stop', UNIT.name)
        raise
    print('SHARED-OPEN-OK', flush=True)
