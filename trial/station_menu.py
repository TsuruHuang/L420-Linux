"""Append or retract just the reviewed GNOME persistent entry."""
def apply(mode,spec,stream):
    image=spec['image']
    before,after=spec['before'],spec['menu']
    path=Path('/boot/kirin-station.gz')

    def baseline():
        checked_stock(spec)
        for name,sha in spec['keep'].items():
            require(name.startswith('kirin-') and '/' not in name and
                    digest(Path('/boot')/name)==sha,'shared boot file')
        for name in ('ubuntu-ram','ubuntu-lan','home','system'):
            require(not os.path.lexists('/boot/kirin-'+name+'.gz'),'retired file')

    require(mode in ('verify','install','remove'),'mode')
    baseline()
    if mode=='install':
        require(digest(MENU)==before['sha256'] and not os.path.lexists(str(path)),'target changed')
        fs=os.statvfs('/boot')
        require(100000000<image['size']<250000000 and 2000<after['size']<8192 and
                fs.f_bavail*fs.f_frsize>image['size']+256*1024*1024,'space')
        add_file(path,image['size'],image['sha256'],stream)
        try:
            data=stream.read(after['size'])
            require(not stream.read(1) and data.startswith(MENU.read_bytes()) and
                    hashlib.sha256(data).hexdigest()==after['sha256'] and
                    data.count(b'menuentry ')==3 and data.count(b'/kirin-station.gz')==1,'menu')
            baseline()
            swap_menu(before['sha256'],data)
        except Exception:
            if digest(MENU)==before['sha256']:
                remove_exact(path,image['sha256'])
            raise
    require(digest(MENU)==after['sha256'] and digest(path)==image['sha256'],'station changed')
    check_menu(MENU)
    if mode=='remove':
        old=MENU.read_bytes()[:before['size']]
        require(hashlib.sha256(old).hexdigest()==before['sha256'],'rollback')
        swap_menu(after['sha256'],old)
        remove_exact(path,image['sha256'])
    baseline()
    print('KIRIN-TRIAL-OK '+mode,flush=True)
