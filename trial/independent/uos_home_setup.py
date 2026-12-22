"""Included once by the Windows installer after the reviewed home helper."""


def create_file(path, data, mode):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fchmod(f.fileno(), mode)
        os.fsync(f.fileno())
    require(trusted(path, mode) == data, 'readback')


def install(record, cfg, program, unit, apply):
    s = library(record)
    alias = Path('/data/Shared')
    with s.prepare():
        s.independent(cfg)
        require(json.loads(trusted(s.CONFIG, 0o600)) == cfg and cfg['table'] == record['table'],
                'unexpected Shared configuration')
        dev = s.device(cfg)
        require(s.run('systemctl', 'is-active', 'kirin-shared.service') == 'active'
                and s.run('systemctl', 'is-enabled', 'kirin-shared.service') == 'enabled',
                'Shared must be running')
        require(s.run('systemctl', 'show', '-p', 'LoadState', '--value', UNIT) == 'not-found',
                'unit exists')
        for path in (RECORD, PROGRAM, SERVICE, TARGET, LINK, WANT, alias):
            require(not os.path.lexists(path), 'occupied destination')
        for path in (RECORD.parent, PROGRAM.parent, SERVICE.parent, TARGET.parent, LINK.parent.parent):
            s.protected_dir(path, 0)
        if os.path.lexists(WANT.parent):
            s.protected_dir(WANT.parent, 0)
        if os.path.lexists(alias.parent):
            s.protected_dir(alias.parent, 0)
            require(not alias.parent.is_mount(), 'unexpected data alias')
        require(s.protected_dir(LINK.parent, 1000).st_ino == record['ubuntu']
                and LINK.parent.stat().st_dev == Path('/').stat().st_dev, 'different Ubuntu home')
        require((LINK.parent/'Shared').resolve(strict=True) == s.PUBLIC, 'unexpected Shared link')
        require(all(int(Path('/sys/fs/ext4/sdd'+n+'/errors_count').read_text()) == 0
                    for n in ('5','8')), 'filesystem errors')
        expose(s, dev, cfg, record, preview=True)
        print('HOME preflight passed', flush=True)
        if not apply:
            return
        TARGET.mkdir(mode=0o700)
        create_file(RECORD, json.dumps(record, sort_keys=True).encode(), 0o600)
        create_file(PROGRAM, program, 0o755)
        create_file(SERVICE, unit, 0o644)
        if not alias.parent.exists():
            alias.parent.mkdir(mode=0o700)
            alias.parent.chmod(0o755)
        os.symlink(s.PUBLIC, alias)
        require(alias.resolve(strict=True) == s.PUBLIC, 'Shared alias')
    s.run('systemctl', 'daemon-reload')
    require(s.run('systemctl', 'show', '-p', 'FragmentPath', '--value', UNIT) == str(SERVICE),
            'service registration')
    s.run(str(PROGRAM), 'on')
    operate('check')
    require(WANT.is_symlink() and WANT.resolve() == SERVICE, 'autostart')
    s.run('runuser', '-u', 'ubuntu', '--', '/usr/bin/ln', '-sT', str(TARGET), str(LINK))
    require(LINK.is_symlink() and LINK.lstat().st_uid == 1000 and LINK.resolve(strict=True) == TARGET,
            'Ubuntu shortcut')
    require((LINK/'Shared').resolve(strict=True) == s.PUBLIC, 'UOS Shared link')
    s.run('sync', '-f', str(PROGRAM))
    print('HOME installed and checked', flush=True)
