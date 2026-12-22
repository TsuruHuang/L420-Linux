"""Swap a verified pair with its smaller copies. Never resize an enrolled file in place."""
LIVE='.kirin-ubuntu-v1'
OTHER='.kirin-ubuntu-v1.compact'
LAYER='kirin-station8-r1.gz'
SIZES={'system':6<<30,'home':2<<30}
STOCK=('grub/grub.cfg','grub/grubenv','initrd.img-5.4.96-arm64-desktop','vmlinuz-5.4.96-arm64-desktop')


def sync_folder(folder):
    fd=os.open(folder,os.O_NOFOLLOW|os.O_DIRECTORY|os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def powered():
    need(Path('/sys/class/power_supply/Mains/online').read_text().strip()=='1'
         and Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','power or Data')


def boot_state(spec,post):
    need(cmd('blockdev','--getro','/dev/sdd2').strip()==b'1','boot protection')
    with volume(2) as boot:
        for key,value in spec['boot'].items():
            expected=hashlib.sha256(spec['new']).hexdigest() if key=='/'+LAYER and post else value
            need(digest(boot/key.lstrip('/'))==expected,'boot mismatch')
        return [digest(boot/key) for key in STOCK]


def parent(data,spec):
    p=data/'root'
    s=p.lstat()
    need(data.is_mount() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0
         and stat.S_IMODE(s.st_mode)==0o700 and s.st_dev==data.stat().st_dev
         and s.st_ino==spec['shared']['anchor'],'data anchor')
    return p


def folder_ok(folder):
    st=folder.lstat()
    need(folder.name in (LIVE,OTHER) and folder.resolve()==folder and stat.S_ISDIR(st.st_mode)
         and not folder.is_mount() and st.st_dev==folder.parent.stat().st_dev
         and st.st_uid==st.st_gid==0 and stat.S_IMODE(st.st_mode)==0o700,'folder')
    need({p.name for p in folder.iterdir()}=={'system.img','home.img'},'unexpected directory entries')


def pair(folder,spec,small,known=None):
    folder_ok(folder)
    marks={}
    ids=[folder.parent.stat().st_ino]
    for kind in SIZES:
        p=folder/(kind+'.img')
        s=p.lstat()
        size=SIZES[kind] if small else (32 if kind=='system' else 16)<<30
        need(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==0 and s.st_nlink==1
             and s.st_dev==folder.stat().st_dev and stat.S_IMODE(s.st_mode)==0o600
             and s.st_size==size and s.st_blocks*512>=size and not cmd('losetup','-j',str(p)),
             'pair file shape or active mapping')
        info,fid=header(p)
        need(info['blocks']*4096==size,'internal length')
        ids.append(fid)
        marks[kind]=list(stamp(p))
        if not small and spec['original']:
            need(marks[kind]==spec['original'][kind]['stamp'],'backup source changed')
    need(hashlib.sha256(json.dumps(ids).encode()).hexdigest()==spec['proof'],'wrong pair')
    if known is not None:
        need(marks==known,'changed pair')
    return marks


def verify_files(folder,spec,hashes=None):
    for kind in SIZES:
        path=folder/(kind+'.img')
        if hashes:
            need(fingerprint(path)==hashes[kind],'readback bytes')
        audit(path,kind,header(path)[1],spec['keep'][kind])


def check_open(folder):
    files={(p.stat().st_dev,p.stat().st_ino) for p in folder.iterdir()}
    for group in Path('/proc').glob('[0-9]*/fd'):
        try:
            for fd in group.iterdir():
                try:
                    s=fd.stat()
                    need((s.st_dev,s.st_ino) not in files,'open image')
                except (ProcessLookupError,FileNotFoundError):
                    pass
        except (ProcessLookupError,FileNotFoundError):
            pass


def restore_times(d,kind,spec,times):
    ram_only(d,d/'trial')
    with image_root(d/'trial',True) as root:
        for rel,mtime in times.items():
            p=root/rel
            need(p.resolve()==p and (p==root or root in p.parents) and p.is_dir()
                 and p.stat().st_dev==root.stat().st_dev,'directory time boundary')
            s=p.stat()
            if s.st_mtime_ns!=mtime:
                os.utime(p,ns=(s.st_atime_ns,mtime),follow_symlinks=False)
    audit(d/'trial',kind,header(d/'trial')[1],spec['keep'][kind])


def export_copy(d,kind,dest):
    ram_only(d,d/'trial')
    src=d/'trial'
    size=SIZES[kind]
    path=dest/(kind+'.img')
    need(dest.name==OTHER and dest.resolve()==dest and not os.path.lexists(path)
         and src.stat().st_size==size and dest.stat().st_dev!=src.stat().st_dev,'output boundary')
    h=hashlib.sha256()
    with path.open('xb',buffering=0) as out, src.open('rb',buffering=0) as f:
        os.fchmod(out.fileno(),0o600)
        os.posix_fallocate(out.fileno(),0,size)
        for _ in range(size//(4<<20)):
            data=f.read(4<<20)
            need(len(data)==4<<20 and out.write(data)==len(data),'short transfer')
            h.update(data)
        need(not f.read(1),'oversize')
        os.fsync(out.fileno())
    sync_folder(dest)
    need(path.stat().st_blocks*512>=size and path.stat().st_size==size,'reservation')
    return h.hexdigest()


def stage(data,spec,state):
    root=parent(data,spec)
    dest=root/OTHER
    need(not os.path.lexists(dest) and os.statvfs(data).f_bavail*4096>12<<30,'staging space')
    powered()
    dest.mkdir(mode=0o700)
    sync_folder(root)
    hashes={}
    for kind in SIZES:
        with scratch() as d:
            need(make_copy(d,kind,spec['proof'])==state['original'][kind],'input changed')
            path=d/'trial'
            need(fingerprint(path)==spec['original'][kind]['digest'],'archive digest')
            note(kind,'source matches backup')
            with image_root(path,False) as r:
                times={'.':r.stat().st_mtime_ns}
                times.update({str(p.relative_to(r)):s.st_mtime_ns for p,s in walk(r) if stat.S_ISDIR(s.st_mode)})
            shrink(d,kind,spec['keep'][kind],True)
            need(header(path)[0]['blocks']*4096==SIZES[kind],'chosen size')
            restore_times(d,kind,spec,times)
            powered()
            hashes[kind]=export_copy(d,kind,dest)
            note(kind,'fully allocated staged copy')
    state['hashes']=hashes
    state['small']=pair(dest,spec,True)
    verify_files(dest,spec,hashes)
    pair(root/LIVE,spec,False,state['original'])


def exchange(root):
    lib=ctypes.CDLL(None,use_errno=True)
    fd=os.open(root,os.O_NOFOLLOW|os.O_DIRECTORY|os.O_RDONLY)
    try:
        # RENAME_EXCHANGE swaps two siblings without replacing either directory.
        need(lib.renameat2(fd,LIVE.encode(),fd,OTHER.encode(),2)==0,'atomic directory exchange')
    finally:
        os.close(fd)


def swap_config(root,boot,spec,state):
    path=boot/LAYER
    need(path.resolve()==path and path.read_bytes()==spec['old'] and spec['new']!=spec['old'],'boot layer')
    pair(root/LIVE,spec,False,state['original'])
    pair(root/OTHER,spec,True,state['small'])
    check_open(root/LIVE)
    check_open(root/OTHER)
    slots=[]
    try:
        for blob in (spec['new'],spec['old']):
            fd,tmp=tempfile.mkstemp(dir=boot,prefix='.gnome-layer-')
            slots.append(Path(tmp))
            with os.fdopen(fd,'wb') as f:
                os.fchmod(f.fileno(),stat.S_IMODE(path.stat().st_mode))
                need(f.write(blob)==len(blob),'layer transfer')
                f.flush()
                os.fsync(f.fileno())
            need(Path(tmp).read_bytes()==blob,'layer readback')
        powered()
        exchange(root)
        try:
            sync_folder(root)
            os.replace(slots[0],path)
            sync_folder(boot)
            need(path.read_bytes()==spec['new'],'published configuration')
            pair(root/LIVE,spec,True,state['small'])
            pair(root/OTHER,spec,False,state['original'])
        except BaseException:
            if path.read_bytes()==spec['new']:
                os.replace(slots[1],path)
                sync_folder(boot)
            need(path.read_bytes()==spec['old'],'rollback layer')
            exchange(root)
            sync_folder(root)
            raise
    finally:
        for slot in slots:
            slot.unlink(missing_ok=True)
        sync_folder(boot)


def release(root,spec,state):
    old=root/OTHER
    pair(root/LIVE,spec,True,state['small'])
    pair(old,spec,False,state['original'])
    check_open(old)
    powered()
    for kind in ('system','home'):
        p=old/(kind+'.img')
        need(p.resolve()==p and p.parent==root/OTHER and list(stamp(p))==state['original'][kind]
             and not cmd('losetup','-j',str(p)),'old image changed')
        p.unlink()
        sync_folder(old)
    old.rmdir()
    sync_folder(root)


def compact(mode,spec):
    try:
        need(mode in ('check','stage','activate','audit','release'),'mode')
        os.environ.clear()
        os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C')
        ready(spec)
        guard()
        initial=views()
        post=mode in ('audit','release')
        stock=boot_state(spec,post)
        session=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        state=spec['prior']
        if mode!='check':
            need(state['stock']==stock and state['session']==session,'session or stock changed')
        with volume(5) as data:
            root=parent(data,spec)
            src=root/(OTHER if post else LIVE)
            old=pair(src,spec,False,state.get('original'))
            check_open(src)
            if mode=='check':
                verify_files(src,spec)
                state=dict(original=old,stock=stock,session=session,available=os.statvfs(data).f_bavail*4096)
            if mode in ('check','stage'):
                need(not os.path.lexists(root/OTHER),'staging name in use')
            else:
                active=root/(LIVE if post else OTHER)
                pair(active,spec,True,state['small'])
                verify_files(active,spec,state['hashes'])
                if mode=='audit':
                    verify_files(src,spec)
        if mode=='stage':
            with volume(5,True) as data:
                stage(data,spec,state)
        if mode=='activate':
            with volume(5,True) as data,volume(2,True) as boot:
                swap_config(parent(data,spec),boot,spec,state)
            cmd('e2fsck','-fn','/dev/sdd2')
            post=True
        if mode=='release':
            with volume(5,True) as data:
                release(parent(data,spec),spec,state)
        need(boot_state(spec,post)==stock,'boot files changed')
        with volume(5) as data:
            root=parent(data,spec)
            if post:
                pair(root/LIVE,spec,True,state['small'])
            if mode=='release':
                need(not os.path.lexists(root/OTHER),'remaining working pair')
                verify_files(root/LIVE,spec,state['hashes'])
            now=os.statvfs(data).f_bavail*4096
            note('Data available bytes and change',now,now-state['available'])
        need(views()==initial and Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','Data')
        print('PROOF '+json.dumps(state),flush=True)
        note(mode,'passed')
    except BaseException as e:
        label=str(e) if type(e) in (ValueError,RuntimeError) else type(e).__name__
        note('stopped',label,[f.lineno for f in traceback.extract_tb(e.__traceback__)][-6:])
        raise SystemExit(1)
