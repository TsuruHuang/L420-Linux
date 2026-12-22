"""Appended to boot_files helpers. Only the panel archive and appended menu entry."""


def apply(mode, spec, stream):
    kms = 'panel_image' in spec
    panel = Path('/boot/kirin-panel-kms.gz' if kms else '/boot/kirin-panel.gz')
    before, after, image = spec['panel_menu' if kms else 'linked_menu'], spec['menu'], spec['image']

    def original(data):
        if kms:
            return data.replace(b'Ubuntu 24.04 Panel KMS', b'Ubuntu 24.04 Panel Test').replace(
                b' /kirin-panel.gz /kirin-panel-kms.gz\n', b' /kirin-panel.gz\n')
        return data[:before['size']]

    def baseline():
        checked_stock(spec)
        if kms:
            require(digest(Path('/boot/kirin-panel.gz')) == spec['panel_image']['sha256'], 'panel base')
        require(digest(IMAGE) == spec['offline']['image']['sha256'] and
                digest(LAN) == spec['previous_lan'] and
                digest(NETWORK) == spec['network_image']['sha256'] and
                digest(Path('/boot/kirin-home.gz')) == spec['home_image']['sha256'] and
                digest(Path('/boot/kirin-system.gz')) == spec['linked_image']['sha256'], 'fallback changed')

    require(mode in ('install', 'verify', 'remove'), 'operation')
    baseline()
    if mode == 'install':
        require(digest(MENU) == before['sha256'] and not os.path.lexists(str(panel)), 'preexisting')
        fs = os.statvfs('/boot')
        require(1024 < image['size'] < 16000000 and before['size'] < after['size'] < 8192 and
                fs.f_bavail*fs.f_frsize > image['size']+256*1024*1024, 'size or space')
        add_file(panel, image['size'], image['sha256'], stream)
        try:
            data = stream.read(after['size'])
            tail = data[before['size']:]
            require(original(data) == MENU.read_bytes() and not stream.read(1)
                    and hashlib.sha256(data).hexdigest() == after['sha256'], 'menu mismatch')
            if kms:
                require(data.count(b' /kirin-panel-kms.gz\n') == data.count(b'Ubuntu 24.04 Panel KMS') == 1,
                        'KMS menu')
            else:
                require(tail.count(b'menuentry ') == tail.count(b' kirin_panel rdinit=/panel-init') == 1
                        and tail.count(b'initrd /kirin-ubuntu-ram.gz /kirin-panel.gz\n') == 1, 'panel menu')
            baseline()
            swap_menu(before['sha256'], data)
        except Exception:
            if digest(MENU) == before['sha256']:
                remove_exact(panel, image['sha256'])
            raise
    require(digest(panel) == image['sha256'] and digest(MENU) == after['sha256'], 'panel changed')
    check_menu(MENU)
    if mode == 'remove':
        old = original(MENU.read_bytes())
        require(hashlib.sha256(old).hexdigest() == before['sha256'], 'rollback')
        baseline()
        swap_menu(after['sha256'], old)
        remove_exact(panel, image['sha256'])
    baseline()
    print('KIRIN-TRIAL-OK '+mode, flush=True)
