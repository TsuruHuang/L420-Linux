"""Developer boot fragment. Data is mounted privately, only the new subtree survives pivot."""
import contextlib

kit = Path('/test22')
target = root
source = ram/'lower'
private = holder/'root/.kirin-test22'
tree = private/'rootfs'


def call(*argv, limit=120):
    sp.run(argv, check=True, stdin=sp.DEVNULL, timeout=limit)


def progress(message):
    print('KIRIN TEST -',message,flush=True)


def directory(path, mode):
    st=path.lstat()
    check(stat.S_ISDIR(st.st_mode) and st.st_uid==st.st_gid==0 and
          stat.S_IMODE(st.st_mode)==mode and st.st_dev==holder.stat().st_dev, 'private directory')


def inspect_tree(device):
    check(holder.is_mount() and holder.stat().st_dev==device.stat().st_rdev, 'wrong Data')
    directory(holder/'root',0o700)
    check((holder/'root').stat().st_ino==cfg['anchor'], 'Data root changed')
    if not os.path.lexists(private):
        v=os.statvfs(holder)
        check(v.f_bavail*v.f_frsize>20<<30 and v.f_favail>500000, 'space')
        return False
    directory(private,0o700)
    directory(tree,0o755)
    for name,value in [('factory-ready',cfg['volume'].encode()),('partition-v1',b'jammy-independent-1\n')]:
        p=tree/'etc/kirin'/name
        check(p.resolve()==p and p.is_file() and p.stat().st_uid==0 and
              p.stat().st_nlink==1 and p.read_bytes()==value, 'incomplete or foreign tree')
    return True


def bind_tree(device):
    cmd('mount','--bind',str(tree),str(root))
    check(root.samefile(tree) and root.stat().st_dev==device.stat().st_rdev and
          cmd('findmnt','-nro','FSROOT','-M',str(root))=='/root/.kirin-test22/rootfs', 'wrong subtree')


def install_tree(device):
    private.mkdir(mode=0o700)
    tree.mkdir(mode=0o755)
    bind_tree(device)
    try:
        source.mkdir()
        with mounted_at(source,'-t','squashfs','-o','loop,ro,nodev,nosuid,noexec',str(ram/'image')):
            copy_and_install()
    finally:
        cmd('umount',str(root))
    os.sync()


def mount_data(device, writable, verify=False):
    check(not root.is_mount() and not holder.is_mount() and
          guard['check_layout'](cfg)==device,'changed Data')
    opts='rw,noatime,errors=remount-ro' if writable else 'ro,noload,noatime,nodev,nosuid,noexec'
    if verify:
        check(not writable, 'verify read only')
        opts='ro,noload,noatime,nodev,nosuid'
    return mounted_at(holder,'-t','ext4','-o',opts,str(device))


def boot():
    check(sys.argv[1] in ('tty1','ttyAMA0') and cmd('findmnt','-nro','FSTYPE','/')=='tmpfs'
          and 'kirin_test22' in args and not any(line.startswith('/dev/') for line in
          Path('/proc/mounts').read_text().splitlines()), 'wrong environment')
    cmd('mount','--make-rprivate','/')
    device=guard['check_layout'](cfg)
    check(len(cfg['parts'])==8 and device==Path('/dev/'+cfg['disk']+'5') and
          {p.name for p in Path('/sys/class/block').glob(cfg['disk']+'[0-9]*')}==
          {cfg['disk']+str(n) for n in range(1,9)}, 'layout')
    for n in (1,2,3,4,6,7,8):
        name=cfg['disk']+str(n)
        with open('/dev/'+name,'rb',buffering=0) as f:
            fcntl.ioctl(f,0x125d,(1).to_bytes(4,'little'))
        check((Path('/sys/class/block')/name/'ro').read_text().strip()=='1','protected partition')
    radio()
    root.mkdir()
    holder.mkdir(mode=0o700)
    with mount_data(device,False):
        ready=inspect_tree(device)
    if not ready:
        progress('New installation. Keep power connected.')
        ram.mkdir(mode=0o700)
        with mounted_at(ram,'-t','tmpfs','-o','size=2048M,mode=700','tmpfs'):
            load(device)
            with mount_data(device,True):
                check(not inspect_tree(device),'unexpected existing tree')
                install_tree(device)
        with mount_data(device,False,verify=True):
            directory(private,0o700)
            directory(tree,0o755)
            bind_tree(device)
            try:
                progress('Checking read-only installation')
                configure('verify')
                check((root/'usr/local/bin/kssh').read_bytes()==(kit/'kssh').read_bytes(),'kssh')
            finally:
                cmd('umount',str(root))
    with mount_data(device,True):
        if not ready:
            permit=tree/'etc/kirin/factory-ready'
            check(permit.resolve()==permit,'permit')
            with permit.open('xb') as out:
                out.write(cfg['volume'].encode())
            os.sync()
        check(inspect_tree(device),'not ready')
        bind_tree(device)
    check(not holder.is_mount() and not os.statvfs(root).f_flag & os.ST_RDONLY,'bind root')
    for name in ('dev','sys','proc','run'):
        d=root/name
        check(d.resolve()==d and d.is_dir() and d.stat().st_uid==0 and not d.stat().st_mode&0o022,'mount target')
    check((root/'usr/lib/systemd/systemd').is_file() and not os.access(root/'usr/sbin/wpa_supplicant',os.X_OK),
          'installed desktop')
    progress('Separate desktop. Existing Ubuntu protected.')
    first_login()
    enter()
