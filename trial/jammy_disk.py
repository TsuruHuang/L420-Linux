"""Persistent Jammy entry. Appended to the audited preview helpers, in RAM."""
import re

image = holder/'root/.kirin-jammy-v1/desktop.img'
state = Path('/jammy-loop')
stamp = root/'etc/kirin/jammy-installed'
common = 'noexec,nodev,nosuid,noatime'


def verify_file():
    check(holder.is_mount() and (holder/'root').lstat().st_ino == cfg['anchor'], 'anchor')
    for path in (holder/'root', image.parent, image):
        st = path.lstat()
        regular = path == image
        check(st.st_dev == holder.stat().st_dev and st.st_uid == st.st_gid == 0 and
              stat.S_IMODE(st.st_mode) == (0o600 if regular else 0o700) and
              (stat.S_ISREG(st.st_mode) if regular else stat.S_ISDIR(st.st_mode)), 'image path')
    check(st.st_nlink == 1 and st.st_size == cfg['capacity'] and st.st_blocks*512 >= st.st_size
          and cfg['volume'] not in (cfg['data'], cfg['swap']), 'image shape')
    guard['clean_ext4'](image, cfg['volume'])


def attach(data, writable):
    cmd('mount','-t','ext4','-o',('rw,errors=remount-ro,' if writable else 'ro,noload,')+common,
        str(data),str(holder))
    verify_file()
    if not writable:
        cmd('e2fsck','-fn',str(image))
    loop = cmd('losetup','--find','--show',*(() if writable else ('-r',)),str(image))
    check(re.fullmatch(r'/dev/loop[0-9]+',loop), 'loop')
    state.write_text(loop)
    cmd('mount','-t','ext4','-o',('rw,errors=remount-ro,nodev,noatime' if writable else
                                'ro,noload,'+common),loop,str(root))


def is_new():
    if set(os.listdir(root)) == {'lost+found'}:
        check((root/'lost+found').is_dir() and not (root/'lost+found').is_symlink() and
              not os.listdir(root/'lost+found'), 'recovered data')
        return True
    check(stamp.is_file() and stamp.resolve()==stamp and stamp.read_text()==cfg['volume']+'\n',
          'not enrolled or incomplete install')
    check(not os.access(root/'usr/sbin/wpa_supplicant',os.X_OK) and
          (root/'etc/systemd/system/wpa_supplicant.service').readlink()==Path('/dev/null') and
          'VERSION_ID="22.04"' in (root/'usr/lib/os-release').read_text().splitlines(), 'desktop changed')
    return False


def release():
    os.sync()
    if Path('/oldroot').is_mount():
        check(state.is_file() and cmd('findmnt','-nro','SOURCE','-M','/oldroot')==state.read_text(),
              'outgoing root')
        nested = Path('/oldroot/run/initramfs')/holder.name
        if not holder.is_mount() and nested.is_mount():
            check(cmd('findmnt','-nro','SOURCE','-M',str(nested))=='/dev/'+cfg['disk']+'5','backing')
            cmd('mount','--make-rprivate','/')
            cmd('mount','--move',str(nested),str(holder))
        check(holder.is_mount(),'backing mount')
        cmd('umount','--recursive','/oldroot')
    if root.is_mount():
        cmd('umount','--recursive',str(root))
    if state.exists():
        detach(state.read_text())
        check(holder.is_mount(),'holder')
        verify_file()
        cmd('e2fsck','-fn',str(image))
        state.unlink()
    if holder.is_mount():
        cmd('umount',str(holder))
    os.sync()
    guard['check_layout'](cfg)


def populate(password):
    lower = ram/'lower'
    lower.mkdir()
    cmd('mount','-t','squashfs','-o','loop,ro,nodev,nosuid',str(ram/'image'),str(lower))
    try:
        print('KIRIN - Installing Ubuntu 22.04. Keep power connected. Please wait.',flush=True)
        sp.run(['cp','-ax','--',str(lower)+'/.',str(root)],check=True,timeout=2700)
    finally:
        cmd('umount',str(lower))
    cmd('umount',str(ram))
    configure(password)
    (root/'etc/kirin').mkdir(exist_ok=True)
    os.sync()
    with stamp.open('x') as f:
        f.write(cfg['volume']+'\n')
    os.sync()
    check(not is_new(), 'install check')
    print('KIRIN - Ubuntu 22.04 installed.',flush=True)


def boot():
    check(sys.argv[1] in ('tty1','ttyAMA0') and cmd('findmnt','-nro','FSTYPE','/')=='tmpfs',
          'wrong entry')
    cmd('mount','--make-rprivate','/')
    data = protect()
    radio()
    holder.mkdir(mode=0o700)
    root.mkdir()
    attach(data,False)
    new = is_new()
    release()
    if new:
        ram.mkdir(mode=0o700)
        cmd('mount','-t','tmpfs','-o','size=2048M,mode=700','tmpfs',str(ram))
        load(data)
        password = create_password()
    check(data==guard['check_layout'](cfg),'layout changed')
    attach(data,True)
    check(is_new()==new,'state changed')
    if new:
        populate(password)
        del password
    else:
        print('KIRIN - Opening installed Ubuntu 22.04.',flush=True)
    enter()


def report(exc):
    print('KIRIN STOP',type(exc).__name__,str(exc)[:90] if isinstance(exc,ValueError) else
          getattr(exc,'errno',''),flush=True)
    if isinstance(exc,sp.CalledProcessError):
        print('Step',exc.cmd[0],exc.returncode,(exc.stderr or b'')[-160:].decode(errors='replace'),flush=True)


if __name__=='__main__':
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    check(os.getpid()==1 and os.getuid()==0 and os.uname().machine=='aarch64'
          and 'kirin_jammy_login' in args,'native pid1')
    shutdown = Path(sys.argv[0]).name=='shutdown'
    if not shutdown:
        try:
            boot()
        except Exception as exc:
            report(exc)
    print('KIRIN - Closing storage. Keep power connected.',flush=True)
    # A layout rejection before the first mount has nothing to release.
    # Re-running that same failed check would trap the operator at shutdown.
    needs_close = shutdown or holder.is_mount() or root.is_mount() or state.exists()
    while needs_close:
        try:
            release()
            break
        except Exception as exc:
            report(exc)
            print('Storage check paused. Keep power connected.',flush=True)
            time.sleep(30)
    print('KIRIN - Storage safely closed.',flush=True)
    if shutdown:
        libc.reboot(0x4321fedc if sys.argv[1]=='poweroff' else 0x01234567)
    print('KIRIN - Stopped. ENTER to return to UOS.',flush=True)
    tty = 'ttyAMA0' if 'console=ttyAMA0' in args else 'tty1'
    with open('/dev/'+tty,'rb',buffering=0) as stream:
        while True:
            if stream.read(1) in (b'\n',b'\r'):
                libc.reboot(0x01234567)
            time.sleep(1)
