"""Fixed additive UOS operations for the RAM desktop. Uses the stock boot helpers."""


def apply(mode, spec, stream):
    bundle = Path('/boot/kirin-desktop.gz')
    before, after, image = spec['kms_menu'], spec['menu'], spec['image']

    def baseline():
        checked_stock(spec)
        for path, expected in [
                (IMAGE, spec['offline']['image']['sha256']), (LAN, spec['previous_lan']),
                (NETWORK, spec['network_image']['sha256']),
                (Path('/boot/kirin-home.gz'), spec['home_image']['sha256']),
                (Path('/boot/kirin-system.gz'), spec['linked_image']['sha256']),
                (Path('/boot/kirin-panel.gz'), spec['panel_image']['sha256']),
                (Path('/boot/kirin-panel-kms.gz'), spec['kms_image']['sha256'])]:
            require(digest(path) == expected, 'fallback changed')

    require(mode in ('install', 'verify', 'remove'), 'operation')
    baseline()
    if mode == 'install':
        require(digest(MENU) == before['sha256'] and not os.path.lexists(str(bundle)), 'preexisting')
        fs = os.statvfs('/boot')
        require(1000000 < image['size'] < 64000000 and before['size'] < after['size'] < 12288 and
                fs.f_bavail*fs.f_frsize > image['size']+256*1024*1024, 'size or space')
        add_file(bundle, image['size'], image['sha256'], stream)
        try:
            data = stream.read(after['size'])
            tail = data[before['size']:]
            require(data[:before['size']] == MENU.read_bytes() and not stream.read(1)
                    and hashlib.sha256(data).hexdigest() == after['sha256']
                    and tail.count(b'menuentry ') == tail.count(b' kirin_desktop rdinit=/desktop-init') == 1
                    and tail.count(b'initrd /kirin-ubuntu-net.gz /kirin-panel.gz /kirin-panel-kms.gz /kirin-desktop.gz\n') == 1,
                    'desktop menu')
            baseline()
            swap_menu(before['sha256'], data)
        except Exception:
            if digest(MENU) == before['sha256']:
                remove_exact(bundle, image['sha256'])
            raise
    require(digest(bundle) == image['sha256'] and digest(MENU) == after['sha256'], 'desktop changed')
    check_menu(MENU)
    if mode == 'remove':
        old = MENU.read_bytes()[:before['size']]
        require(hashlib.sha256(old).hexdigest() == before['sha256'], 'rollback')
        baseline()
        swap_menu(after['sha256'], old)
        remove_exact(bundle, image['sha256'])
    baseline()
    print('KIRIN-TRIAL-OK '+mode, flush=True)
