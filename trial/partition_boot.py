"""PID 1, assembled with the verified Daily radio and pivot_root functions."""


def boot():
    check(sys.argv[1] in ('tty1','ttyAMA0') and cmd('findmnt','-nro','FSTYPE','/')=='tmpfs',
          'initial root')
    check(not any(line.startswith('/dev/') for line in Path('/proc/mounts').read_text().splitlines()),
          'mounted device')
    cmd('mount','--make-rprivate','/')
    device = guard['check_layout'](cfg)
    check(device == Path('/dev/'+cfg['disk']+'8') and len(cfg['parts'])==8,'partition')
    for n in range(1,8):
        name=cfg['disk']+str(n)
        with open('/dev/'+name,'rb',buffering=0) as f:
            fcntl.ioctl(f,0x125d,(1).to_bytes(4,'little'))
        check((Path('/sys/class/block')/name/'ro').read_text().strip()=='1','protected partition')
    check(cmd('blockdev','--getro',str(device))=='0','root is read-only')
    radio()
    root.mkdir()
    cmd('mount','-t','ext4','-o','ro,noload,noatime,nodev',str(device),str(root))
    try:
        marker = root/'etc/kirin/partition-v1'
        check(root.is_mount() and root.stat().st_dev==device.stat().st_rdev and
              marker.resolve()==marker and marker.stat().st_uid==0 and
              marker.read_bytes()==b'jammy-independent-1\n','installation marker')
        check((root/'usr/lib/systemd/systemd').is_file() and
              not os.access(root/'usr/sbin/wpa_supplicant',os.X_OK),'installation')
        for name in ('dev','sys','proc','run'):
            directory = root/name
            check(directory.resolve()==directory and directory.is_dir() and
                  directory.stat().st_uid==0 and not directory.stat().st_mode&0o022,'mount target')
    finally:
        cmd('umount',str(root))
    check(guard['check_layout'](cfg)==device,'layout changed')
    cmd('mount','-t','ext4','-o','rw,noatime,errors=remount-ro',str(device),str(root))
    check(root.stat().st_dev==device.stat().st_rdev and not os.statvfs(root).f_flag & os.ST_RDONLY,
          'read-write Ubuntu')
    print('KIRIN - Dedicated Ubuntu root. Data is not mounted.',flush=True)
    enter()


if __name__=='__main__':
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    check(os.getpid()==1 and os.getuid()==0 and os.uname().machine=='aarch64' and
          {'kirin_jammy_login','kirin_partition'}<=set(args),'native PID 1')
    try:
        boot()
    except Exception as error:
        report(error)
    if Path('/layout.py').is_file() and root.is_mount():
        try:
            cmd('umount','--recursive',str(root))
            os.sync()
        except Exception as error:
            report(error)
            print('KIRIN STOP - Disk busy. Keep power connected.',flush=True)
            while True:
                time.sleep(60)
    print('KIRIN STOP - Confirm before ENTER to restart.',flush=True)
    with open('/dev/'+sys.argv[1],'rb',buffering=0) as stream:
        while stream.read(1) not in (b'\n',b'\r'):
            time.sleep(1)
    libc.reboot(0x01234567)
    while True:
        time.sleep(60)
