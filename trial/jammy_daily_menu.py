"""Fixed menu transition. Delete only archived project files after verifying the new menu."""
def apply(mode, spec, stream):
    require(mode in ('compact','install','verify','remove','fallback'), 'mode')
    keep, retired = spec['keep'], spec['retired']
    before, after, image = spec['before'], spec['menu'], spec['image']
    directory = Path('/boot')
    addon = directory/'kirin-daily.gz'
    require(sorted(retired)==RETIRE and not set(keep).intersection(retired),'archive list')
    require(all(k.startswith('kirin-') and '/' not in k and k.endswith('.gz') for k in keep),'names')

    def baseline():
        checked_stock(spec)
        for name, sha in keep.items():
            require(digest(directory/name)==sha,'shared file')

    def current():
        require(digest(MENU)==after['sha256'] and digest(addon)==image['sha256'],'desktop changed')
        check_menu(MENU)

    baseline()
    if mode in ('compact','install','remove'):
        require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'ac')
    fallback = spec['fallback'].encode()
    require(hashlib.sha256(fallback).hexdigest()==spec['fallback_sha'] and
            fallback.count(b'menuentry ')==2 and b'/kirin-retry.gz' in fallback
            and b'/kirin-reserve.gz' in fallback and b'/kirin-daily.gz' not in fallback and
            all(name.encode() not in fallback for name in retired),'fallback')
    if mode=='compact':
        require(digest(MENU)==before['sha256'] and not os.path.lexists(str(addon)),'old menu')
        for name, sha in retired.items():
            require(digest(directory/name)==sha and (directory/name).lstat().st_nlink==1,'backup mismatch')
        swap_menu(before['sha256'],fallback)
        check_menu(MENU)
        baseline()
        for name, sha in retired.items():
            require(digest(MENU)==spec['fallback_sha'],'menu changed')
            remove_exact(directory/name,sha)
    require(all(not os.path.lexists(str(directory/name)) for name in retired),'cleanup incomplete')
    if mode in ('compact','fallback','install'):
        require(digest(MENU)==spec['fallback_sha'] and not os.path.lexists(str(addon)),'fallback readback')
        check_menu(MENU)
    if mode=='install':
        fs = os.statvfs(str(directory))
        require(190000000<image['size']<210000000 and fs.f_bavail*fs.f_frsize>image['size']+512*1024**2,'space')
        add_file(addon,image['size'],image['sha256'],stream)
        try:
            data = stream.read(after['size'])
            require(not stream.read(1) and hashlib.sha256(data).hexdigest()==after['sha256']
                    and data.count(b'menuentry ')==2 and data.count(b'/kirin-daily.gz')==1
                    and data.count(b'/kirin-reserve.gz')==1
                    and all(name.encode() not in data for name in retired),'new menu')
            baseline()
            swap_menu(spec['fallback_sha'],data)
        except Exception:
            if digest(MENU)==spec['fallback_sha']:
                remove_exact(addon,image['sha256'])
            raise
    if mode in ('install','verify','remove'):
        current()
    if mode=='remove':
        swap_menu(after['sha256'],fallback)
        require(digest(MENU)==spec['fallback_sha'],'fallback readback')
        remove_exact(addon,image['sha256'])
    baseline()
    print('KIRIN-TRIAL-OK '+mode,flush=True)
