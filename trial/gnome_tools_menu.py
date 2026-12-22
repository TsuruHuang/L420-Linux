"""Attach only to the validated GNOME RAM entry. No changes to other archives."""


def apply(mode, spec, stream):
    bundle = Path('/boot/kirin-gnome-tools.gz')
    before, after, image = spec['gnome_menu'], spec['menu'], spec['image']
    old = b' /kirin-gnome.gz\n'
    new = b' /kirin-gnome.gz /kirin-gnome-tools.gz\n'
    tools = bundle
    debug = 'tools_image' in spec
    if debug:
        bundle = Path('/boot/kirin-gnome-debug.gz')
        before = spec['tools_menu']
        old, new = new, new[:-1]+b' /kirin-gnome-debug.gz\n'

    def baseline():
        checked_stock(spec)
        if debug:
            require(digest(tools) == spec['tools_image']['sha256'], 'input attachment changed')
        for path, key in [(NETWORK, 'network_image'), (Path('/boot/kirin-panel.gz'), 'panel_image'),
                          (Path('/boot/kirin-panel-kms.gz'), 'kms_image'),
                          (Path('/boot/kirin-desktop.gz'), 'desktop_image'),
                          (Path('/boot/kirin-gnome.gz'), 'gnome_image')]:
            require(digest(path) == spec[key]['sha256'], 'shared attachment changed')
        require(all(not os.path.lexists(str(p)) for p in
                    (IMAGE, LAN, Path('/boot/kirin-home.gz'), Path('/boot/kirin-system.gz'))), 'unexpected old files')

    require(mode in ('install', 'verify', 'remove'), 'operation')
    baseline()
    if mode == 'install':
        require(digest(MENU) == before['sha256'] and not os.path.lexists(str(bundle)), 'preexisting')
        fs = os.statvfs('/boot')
        require(4096 < image['size'] < 262144 and 1000 < after['size'] < 8192 and
                fs.f_bavail*fs.f_frsize > image['size']+256*1024*1024, 'size or space')
        add_file(bundle, image['size'], image['sha256'], stream)
        try:
            data = stream.read(after['size'])
            require(not stream.read(1) and hashlib.sha256(data).hexdigest() == after['sha256'] and
                    data.count(new) == 1 and data == MENU.read_bytes().replace(old, new), 'menu')
            baseline()
            swap_menu(before['sha256'], data)
        except Exception:
            if digest(MENU) == before['sha256']:
                remove_exact(bundle, image['sha256'])
            raise
    require(digest(bundle) == image['sha256'] and digest(MENU) == after['sha256'], 'tools changed')
    check_menu(MENU)
    if mode == 'remove':
        data = MENU.read_bytes().replace(new, old)
        require(hashlib.sha256(data).hexdigest() == before['sha256'], 'rollback')
        baseline()
        swap_menu(after['sha256'], data)
        remove_exact(bundle, image['sha256'])
    baseline()
    print('KIRIN-TRIAL-OK '+mode, flush=True)
