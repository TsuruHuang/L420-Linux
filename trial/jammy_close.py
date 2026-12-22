"""Keep native PID 1 and every storage handle outside the desktop's mount and PID view."""
def desktop():
    # Changing PID namespace affects *future* children. Use an intermediary so
    # our storage tools still run in the initial PID namespace after shutdown.
    worker = os.fork()
    if worker == 0:
        try:
            check(libc.unshare(0x20000000 | 0x20000)==0,'desktop namespaces')
            child = os.fork()
            if child == 0:
                check(os.getpid()==1,'desktop pid')
                check(libc.mount(None,b'/',None,0x40000 | 0x4000,None)==0,'private mounts')
                check(libc.umount2(b'/proc',0)==0,'release proc')
                check(libc.mount(b'proc',b'/proc',b'proc',14,None)==0,'desktop proc')
                check(os.path.samefile('/proc/self','/proc/1'),'desktop view')
                enter()
                os._exit(20)
            _,status = os.waitpid(child,0)
            if os.WIFSIGNALED(status):
                sig = os.WTERMSIG(status)
                if sig == signal.SIGINT:
                    os._exit(10)
                if sig == signal.SIGHUP:
                    os._exit(11)
        except BaseException as e:
            report(e)
        os._exit(20)
    _,status=os.waitpid(worker,0)
    check(os.WIFEXITED(status) and os.WEXITSTATUS(status) in (10,11),'unexpected desktop stop')
    return 'poweroff' if os.WEXITSTATUS(status)==10 else 'reboot'


def close_disk():
    check(os.getpid()==1 and os.getuid()==0 and 'kirin_close' in args and
          cmd('findmnt','-nro','FSTYPE','/')=='tmpfs','storage supervisor')
    os.sync()
    if root.is_mount():
        check(state.is_file() and cmd('findmnt','-nro','SOURCE','-M',str(root))==state.read_text(),
              'outgoing root')
        if not os.statvfs(root).f_flag & os.ST_RDONLY:
            print('KIRIN 2 - Sealing Ubuntu.',flush=True)
            try:
                cmd('mount','-t','ext4','-o','remount,ro,nodev,noatime',state.read_text(),str(root))
            except sp.CalledProcessError:
                print('KIRIN - Attempting normal unmount.',flush=True)
        cmd('umount',str(root))
    if state.exists():
        check(holder.is_mount() and cmd('findmnt','-nro','SOURCE','-M',str(holder))==
              '/dev/'+cfg['disk']+'5','backing disk')
        detach(state.read_text())
        check(not cmd('losetup','-j',str(image)),'still mapped')
        print('KIRIN 3 - Checking Ubuntu.',flush=True)
        verify_file(detached=True)
        if not os.statvfs(holder).f_flag & os.ST_RDONLY:
            reserve_home(image,cfg['capacity'],lambda:guard['clean_ext4'](image,cfg['volume']),1024**3)
        verify_file()
        cmd('e2fsck','-fn',str(image))
        state.unlink()
    if holder.is_mount():
        cmd('umount',str(holder))
    os.sync()
    guard['check_layout'](cfg)


def boot():
    check(sys.argv[1] in ('tty1','ttyAMA0') and cmd('findmnt','-nro','FSTYPE','/')=='tmpfs',
          'wrong entry')
    cmd('mount','--make-rprivate','/')
    data=protect()
    radio()
    holder.mkdir(mode=0o700)
    root.mkdir()
    attach(data,False)
    check(not is_new(),'installed desktop required')
    close_disk()
    check(data==guard['check_layout'](cfg),'layout changed')
    attach(data,True)
    check(not is_new(),'changed desktop')
    print('KIRIN - Storage supervisor ready.',flush=True)
    return desktop()


if __name__=='__main__':
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    check(os.getpid()==1 and os.getuid()==0 and os.uname().machine=='aarch64'
          and {'kirin_close','kirin_jammy_login'}<=set(args),'native pid1')
    action=None
    try:
        action=boot()
    except Exception as e:
        report(e)
    print('KIRIN 1 - Closing storage. Keep power connected.',flush=True)
    if action or holder.is_mount() or root.is_mount() or state.exists():
        while True:
            try:
                drain()
                close_disk()
                break
            except Exception as e:
                report(e)
                print('Storage check paused. Keep power connected.',flush=True)
                time.sleep(15)
    print('KIRIN 4 - Storage safely closed.',flush=True)
    if action:
        print('KIRIN 5 - '+action,flush=True)
        libc.reboot(0x4321fedc if action=='poweroff' else 0x01234567)
    print('KIRIN - Stopped. ENTER to return to UOS.',flush=True)
    tty = 'ttyAMA0' if 'console=ttyAMA0' in args else 'tty1'
    with open('/dev/'+tty,'rb',buffering=0) as stream:
        while True:
            if stream.read(1) in (b'\n',b'\r'):
                libc.reboot(0x01234567)
            time.sleep(1)
