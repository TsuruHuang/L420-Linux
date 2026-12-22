"""Persistent System hooks. Network setup stays in the separate RAM mount tree."""
holder=S['HOLDER']
home=S['HOME']


def start_isolated():
    S['check_layout'](spec)
    require('kirin_system' in Path('/proc/cmdline').read_text().split(),'mode')
    cmd('mount','--make-rprivate','/')
    start_link(spec['disk']=='vda')


def record_session():
    # One fixed-format marker for UOS to read after the trial. No network identity.
    connected=Path('/run/link-connected').exists()
    reply=Path('/run/link-login')
    online=connected and reply.exists() and reply.read_text()=='ok'
    marker=root/'etc/kirin/linked-v1'
    require(root.is_mount() and marker.parent.resolve()==marker.parent and
            marker.parent.stat().st_dev==root.stat().st_dev and
            marker.parent.stat().st_uid==0 and not marker.parent.stat().st_mode & 0o022,'marker parent')
    label='online' if online else ('lan' if connected else 'offline')
    if marker.exists():
        st=marker.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1 and
                st.st_size<32 and marker.read_text().strip() in ('offline','lan','online'),'existing marker')
    temporary=marker.with_suffix('.new')
    with temporary.open('x') as out:
        print(label,file=out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(temporary,marker)
    print('KIRIN LINK - Session',label,flush=True)


def seal():
    # Best effort before disconnecting either loop. Normal unmount and full
    # clean checks still apply if remount is unsupported on the vendor kernel.
    for name,path,dev in (('system',root,loop),('home',home,volume.loop)):
        try:
            if not dev or not path.is_mount() or cmd('findmnt','-nro','SOURCE','-M',str(path))!=dev:
                continue
            if not os.statvfs(path).f_flag & os.ST_RDONLY:
                cmd('mount','-t','ext4','-o','remount,ro,nosuid,nodev,noatime',dev,str(path))
            require(os.statvfs(path).f_flag & os.ST_RDONLY,'read only')
            print('KIRIN CLOSE -',name,'read only',flush=True)
        except Exception as error:
            print('KIRIN CLOSE -',name,'remount unavailable',type(error).__name__,flush=True)
