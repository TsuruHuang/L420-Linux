"""Append a RAM-only storage inspection entry. Do not touch the factory default."""
def apply(mode, spec, stream):
    require(mode in ('install','verify','remove'), 'mode')
    old, new, addon = spec['before'],spec['menu'],spec['image']
    path = Path('/boot/kirin-data-check.gz')
    def baseline():
        checked_stock(spec)
        require(set(spec['keep'])=={'kirin-daily.gz','kirin-ubuntu-net.gz',
                                    'kirin-station.gz','kirin-reserve.gz'},'shared names')
        for name, sha in spec['keep'].items():
            require(digest(path.parent/name)==sha,'shared attachment')
        check_menu(MENU)
    def current():
        require(digest(MENU)==new['sha256'] and digest(path)==addon['sha256'],'changed')
        data = MENU.read_bytes()
        require(hashlib.sha256(data[:old['size']]).hexdigest()==old['sha256'],'original prefix')
        return data[:old['size']]
    baseline()
    if mode in ('install','remove'):
        require(any(x.read_text().strip()=='1' for x in Path('/sys/class/power_supply').glob('*/online')),'ac')
    if mode=='install':
        require(digest(MENU)==old['sha256'] and not os.path.lexists(str(path)),'unexpected menu')
        fs = os.statvfs('/boot')
        require(1000<addon['size']<100000 and fs.f_bavail*fs.f_frsize>addon['size']+512*1024**2,'space')
        require(old['size']<new['size']<8192,'size')
        add_file(path,addon['size'],addon['sha256'],stream)
        try:
            data = stream.read(new['size'])
            require(not stream.read(1) and data.startswith(MENU.read_bytes()) and
                    hashlib.sha256(data).hexdigest()==new['sha256'] and
                    data.count(b'menuentry ')==3 and data.count(b'/kirin-data-check.gz')==1 and
                    data.count(b' noresume ')==3 and data.count(b' kirin_data_check')==1,'new menu')
            baseline()
            swap_menu(old['sha256'],data)
        except Exception:
            if digest(MENU)==old['sha256']:
                remove_exact(path,addon['sha256'])
            raise
    prior = current()
    if mode=='remove':
        swap_menu(new['sha256'],prior)
        require(digest(MENU)==old['sha256'],'old menu')
        remove_exact(path,addon['sha256'])
    baseline()
    print('KIRIN-TRIAL-OK '+mode,flush=True)
