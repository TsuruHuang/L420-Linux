"""Read the signed-source desktop into RAM. Publish only the private home directory."""
import re

profile = holder/'root/.kirin-jammy-home-v1'
stage = profile.with_name(profile.name+'.new')
home = root/'home/ubuntu'
options = 'nodev,nosuid,noatime'


def private(path, owner=0):
    st = path.lstat()
    check(stat.S_ISDIR(st.st_mode) and st.st_dev == holder.stat().st_dev and
          stat.S_IMODE(st.st_mode) == 0o700 and st.st_uid == st.st_gid == owner, 'home directory')
    return st.st_ino


def account():
    check(holder.is_mount() and private(holder/'root') == cfg['anchor'], 'anchor')
    check(not os.path.lexists(stage), 'unfinished profile')
    if not os.path.lexists(profile):
        return None
    private(profile)
    private(profile/'ubuntu', 1000)
    path = profile/'account'
    st = path.lstat()
    check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == st.st_gid == 0 and
          st.st_dev == holder.stat().st_dev and stat.S_IMODE(st.st_mode) == 0o600 and
          40 <= st.st_size <= 256, 'profile metadata')
    value = path.read_bytes()
    check(re.fullmatch(rb'\$(?:y|6)\$[./a-zA-Z0-9$=]{36,250}', value), 'login format')
    return value


def publish():
    # Only a password verifier is saved. Never put the password in argv or a log.
    hashed, = [row.split(b':')[1] for row in (root/'etc/shadow').read_bytes().splitlines()
               if row.startswith(b'ubuntu:')]
    check(re.fullmatch(rb'\$(?:y|6)\$[./a-zA-Z0-9$=]{36,250}', hashed), 'password format')
    stage.mkdir(mode=0o700)
    target = stage/'ubuntu'
    target.mkdir(mode=0o700)
    for name in ('.bashrc', '.bash_logout', '.profile'):
        src = home/name
        if src.is_file() and not src.is_symlink():
            shutil.copyfile(src, target/name)
            os.chown(target/name, 1000, 1000)
    os.chown(target, 1000, 1000)
    with (stage/'account').open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(hashed)
        stream.flush()
        os.fsync(stream.fileno())
    os.sync()
    check(not os.path.lexists(profile), 'profile appeared')
    stage.rename(profile)
    os.sync()
    check(account() == hashed, 'profile readback')


def start_home(data):
    cmd('mount','-t','ext4','-o','ro,noload,noexec,'+options,str(data),str(holder))
    previous = account()
    cmd('umount',str(holder))
    # No writable disk while waiting for input or preparing Ubuntu.
    configure(create_password() if previous is None else previous, previous is not None)
    check(guard['check_layout'](cfg) == data and home.resolve() == home and
          home.is_dir() and not home.is_mount(), 'home target')
    cmd('mount','-t','ext4','-o','rw,errors=remount-ro,'+options,str(data),str(holder))
    check(account() == previous, 'profile changed')
    fs = os.statvfs(holder)
    check(fs.f_bavail * fs.f_frsize >= 2*1024**3, 'low space')
    if previous is None:
        publish()
    cmd('mount','--bind',str(profile/'ubuntu'),str(home))
    check(home.samefile(profile/'ubuntu') and home.is_mount() and
          os.statvfs(home).f_flag & os.ST_NOSUID and os.statvfs(home).f_flag & os.ST_NODEV,
          'home mount')
    cmd('umount',str(holder))
    check(not holder.is_mount(), 'data visible')
    print('KIRIN - Personal files on disk. System in RAM.', flush=True)


def boot():
    check(sys.argv[1] in ('tty1','ttyAMA0') and cmd('findmnt','-nro','FSTYPE','/')=='tmpfs',
          'wrong entry')
    cmd('mount','--make-rprivate','/')
    data = protect()
    radio()
    holder.mkdir(mode=0o700)
    ram.mkdir(mode=0o700)
    cmd('mount','-t','tmpfs','-o','size=5120M,mode=700','tmpfs',str(ram))
    load(data)
    for p in (ram/'lower',ram/'upper',ram/'work',root):
        p.mkdir()
    cmd('mount','-t','squashfs','-o','loop,ro,nodev,nosuid',str(ram/'image'),str(ram/'lower'))
    cmd('mount','-t','overlay','-o',f'lowerdir={ram}/lower,upperdir={ram}/upper,workdir={ram}/work',
        'overlay',str(root))
    cmd('umount',str(ram/'lower'))
    start_home(data)
    enter()


if __name__ == '__main__':
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    check(os.getpid()==1 and os.getuid()==0 and os.uname().machine=='aarch64' and
          {'kirin_jammy_login','kirin_daily'} <= set(args), 'native PID 1')
    try:
        boot()
    except Exception as exc:
        report(exc)
    # Fail closed before pivot. No implicit restart on a storage or login error.
    while True:
        try:
            check(Path('/layout.py').is_file(), 'root changed')
            for p in (home, holder):
                if p.is_mount():
                    cmd('umount',str(p))
            os.sync()
            break
        except Exception as exc:
            report(exc)
            time.sleep(15)
    print('KIRIN STOP - Confirm before ENTER to restart.',flush=True)
    with open('/dev/'+sys.argv[1],'rb',buffering=0) as stream:
        while True:
            if stream.read(1) in (b'\n',b'\r'):
                libc.reboot(0x01234567)
            time.sleep(1)
