"""Native Ubuntu entry and return to RAM. Only a verified, enrolled disk is accepted."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import signal
import stat
import subprocess as sp
import sys
import time

S = runpy.run_path('/usr/local/sbin/kirin-home')
require, cmd = S['require'], S['command']
spec = json.loads(Path('/etc/kirin/home.json').read_text())
layers = json.loads(Path('/etc/kirin/sources.json').read_text())
system = S['IMAGE'].with_name('system.img')
home = S['HOME']
container = Path('/system-volume')
root = Path('/desktop')
target = container/'.noble-desktop-v1'
partial = container/'.noble-desktop-v1.new'
volume = S['Volume']()
libc = ctypes.CDLL(None, use_errno=True)
loop = None
radio = None
state = Path('/l420-loops')


def system_check(cfg):
    st = system.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == st.st_gid == 0
            and stat.S_IMODE(st.st_mode) == 0o600 and st.st_dev == system.parent.stat().st_dev
            and st.st_size == cfg['system_size'] and st.st_blocks*512 >= st.st_size, 'system image')
    require(len({cfg[k] for k in ('home','system','swap','data')}) == 4, 'volume identities')
    S['clean_ext4'](system, cfg['system'])


def protect():
    S['check_layout'](spec)
    require(not any(line.startswith('/dev/') for line in Path('/proc/mounts').read_text().splitlines()),
            'unexpected storage')
    import fcntl
    for n in (1,2,3,4,6,7):
        dev = '/dev/'+spec['disk']+str(n)
        with open(dev,'rb',buffering=0) as fd:
            fcntl.ioctl(fd, 0x125d, (1).to_bytes(4,'little'))  # BLKROSET until reboot
        require((Path('/sys/class/block')/Path(dev).name/'ro').read_text().strip()=='1','read-only guard')


def folder(path):
    st = path.lstat()
    require(path.resolve()==path and stat.S_ISDIR(st.st_mode) and st.st_uid==0
            and not st.st_mode & 0o022, 'unsafe path '+path.name)


def verified_source(name):
    src = home/'.kirin-noble-source'/name
    size, expected = layers[name]
    st = src.lstat()
    require(src.resolve()==src and stat.S_ISREG(st.st_mode) and st.st_nlink==1 and
            st.st_uid==1000 and st.st_dev==home.stat().st_dev and st.st_size==size, 'source file')
    with src.open('rb') as f:
        require(hashlib.file_digest(f,'sha256').hexdigest()==expected, 'source digest')
    return src


def unmount(path):
    if path.is_mount():
        cmd('umount',str(path))


def create_password():
    import termios
    with open('/dev/tty1','r+b',buffering=0) as console:
        def read(prompt):
            old = termios.tcgetattr(console)
            new = termios.tcgetattr(console)
            new[3] &= ~(termios.ECHO | termios.ECHONL)
            termios.tcsetattr(console,termios.TCSAFLUSH,new)
            try:
                console.write(prompt)
                data = console.readline(130)
            finally:
                termios.tcsetattr(console,termios.TCSAFLUSH,old)
                console.write(b'\n')
            require(data not in (b'',b'\n'),'setup cancelled before installation')
            return data[:-1] if data.endswith(b'\n') else b''

        console.write(b'\nKIRIN - Set Ubuntu login. 10-128 English characters. Input is hidden.\n')
        while True:
            password = read(b'Create password: ')
            if (10<=len(password)<=128 and all(32<=c<=126 for c in password)
                    and password==read(b'Repeat password: ')):
                return password
            console.write(b'Invalid length, input or mismatch. Try again.\n')


def install():
    password = create_password()
    fs = os.statvfs(container)
    require(fs.f_bavail*fs.f_frsize > 6*1024**3, 'space')
    print('KIRIN - Verifying Ubuntu Desktop. Keep power connected.',flush=True)
    for path in ('/lower','/locale','/merged'):
        Path(path).mkdir()
    try:
        for path, name in (('/lower','minimal.squashfs'),('/locale','minimal.zh.squashfs')):
            cmd('mount','-t','squashfs','-o','ro,loop,nodev,nosuid',str(verified_source(name)),path)
        cmd('mount','-t','overlay','-o','ro,lowerdir=/locale:/lower','overlay','/merged')
        require(Path('/merged/usr/sbin/gdm3').is_file() and Path('/merged/usr/bin/gnome-shell').is_file(),
                'desktop media')
        partial.mkdir(mode=0o755)
        print('KIRIN - Installing official desktop. Several minutes. Do not turn off.',flush=True)
        sp.run(['cp','-ax','--','/merged/.',str(partial)],check=True,timeout=2700)
    finally:
        for path in ('/merged','/locale','/lower'):
            unmount(Path(path))
    for name in ('dev','proc','sys','etc','home','run','usr','var'):
        folder(partial/name)
    cmd('mount','--bind','/dev',str(partial/'dev'))
    try:
        cmd('mount','-t','proc','proc',str(partial/'proc'))
        try:
            sp.run(['/usr/bin/python3','-ISBu','/setup.py',str(partial)],
                   input=password+b'\n',check=True,timeout=180)
        finally:
            unmount(partial/'proc')
    finally:
        unmount(partial/'dev')
    (partial/'etc/kirin/installed').write_text(spec['system']+'\n')
    os.sync()
    partial.rename(target)
    os.sync()
    print('KIRIN - Installed Ubuntu Desktop.',flush=True)


def start_radio():
    pid = os.fork()
    if pid:
        return pid
    try:
        os.setsid()
        os.umask(0o077)
        require(libc.unshare(0x20000)==0, 'radio namespace')
        cmd('mount','--make-rprivate','/')
        require(not S['HOLDER'].is_mount() and not home.is_mount(),'radio storage')
        os.environ.clear()
        os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
        Path('/run/kirin-ssh').mkdir(mode=0o700)
        runpy.run_path('/radio.py')['radio']()
        if Path('/sys/class/net/wlan0').exists():
            signal.pause()
    except BaseException as exc:
        print('KIRIN - Wi-Fi unavailable',type(exc).__name__,flush=True)
    os._exit(0)


def boot():
    global loop, radio
    require(sys.argv[1] in ('tty1','ttyAMA0') and 'kirin_system' in args and
            cmd('findmnt','-nro','FSTYPE','/')=='tmpfs','wrong entry')
    cmd('mount','--make-rprivate','/')
    protect()
    radio = start_radio()
    for _ in range(200):
        if Path('/run/kirin-radio').is_socket() or os.waitpid(radio,os.WNOHANG)[0]:
            break
        time.sleep(.2)
    volume.start(system_check,system)
    loop = cmd('losetup','--find','--show',str(system))
    require(re.fullmatch(r'/dev/loop[0-9]+',loop) and loop!=volume.loop,'system loop')
    state.write_text(loop+' '+volume.loop)
    container.mkdir(mode=0o700)
    cmd('mount','-t','ext4','-o','rw,nodev,nosuid,noatime,errors=remount-ro',loop,str(container))
    folder(container)
    folder(container/'etc/kirin')
    require((container/'etc/kirin/system-id').read_text().strip()==spec['system'],'enrollment')
    if not os.path.lexists(target):
        require(not os.path.lexists(partial),'incomplete installation')
        install()
    for name in ('','run','proc','sys','dev','home','etc/kirin'):
        folder(target/name)
    require((target/'etc/kirin/installed').read_text().strip()==spec['system'] and
            not os.access(target/'usr/sbin/wpa_supplicant',os.X_OK),'desktop identity or radio guard')
    root.mkdir()
    cmd('mount','--bind',str(target),str(root))
    cmd('mount','-o','remount,bind,rw,nodev,suid,exec',str(root))
    cmd('umount',str(container))
    cmd('mount','-t','tmpfs','-o','mode=755,nosuid,nodev','tmpfs',str(root/'run'))
    (root/'run/initramfs').mkdir(mode=0o700)
    if Path('/run/kirin-radio').is_socket():
        endpoint = root/'run/kirin-radio'
        endpoint.touch()
        cmd('mount','--bind','/run/kirin-radio',str(endpoint))
        print('KIRIN - Isolated Wi-Fi ready.',flush=True)
    folder(root/'home/ubuntu')
    cmd('mount','--move',str(home),str(root/'home/ubuntu'))
    Path('/oldroot').mkdir(mode=0o700)
    os.chmod('/',0o700)
    os.sync()
    print('KIRIN - Starting Ubuntu login.',flush=True)
    os.chdir(root)
    # A private tmpfs stays at /run/initramfs for systemd's final shutdown handoff.
    moved = []
    try:
        for name in (b'dev',b'sys',b'proc'):
            require(libc.mount(b'/'+name,name,None,8192,None)==0,'move virtual filesystem')
            moved.append(name)
        require(libc.syscall(41,b'.',b'run/initramfs')==0,'pivot root')
    except Exception:
        for name in reversed(moved):
            libc.mount(name,b'/'+name,None,8192,None)
        os.chdir('/')
        raise
    os.chdir('/')
    os.execve('/sbin/init',['/sbin/init'],dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LANG='C.UTF-8'))


def detach(dev):
    require(re.fullmatch(r'/dev/loop[0-9]+',dev),'loop identifier')
    marker=Path('/sys/class/block')/Path(dev).name/'loop/backing_file'
    if marker.exists():
        cmd('losetup','-d',dev)
    for _ in range(100):
        if not marker.exists():
            return
        time.sleep(.1)
    raise RuntimeError('disk still in use')


def close():
    os.sync()
    if Path('/oldroot').is_mount():
        require(state.is_file() and cmd('findmnt','-nro','SOURCE','-M','/oldroot')==
                state.read_text().split()[0]+'[/.noble-desktop-v1]', 'outgoing root')
        cmd('umount','--recursive','/oldroot')
    if root.is_mount():
        cmd('umount','--recursive',str(root))
    unmount(container)
    unmount(home)
    if state.exists():
        for dev in state.read_text().split():
            detach(dev)
    elif volume.loop:
        detach(volume.loop)
    holder = S['HOLDER']
    if state.exists():
        require(holder.is_mount(), 'volume holder missing')
    if holder.is_mount():
        data = Path('/dev/'+spec['disk']+'5')
        require(cmd('findmnt','-nro','SOURCE','-M',str(holder))==str(data),'outer disk')
        if state.exists():
            clean = lambda: S['clean_ext4'](S['IMAGE'],spec['home'])
            S['reserve_home'](S['IMAGE'],spec['size'],clean,1024**3)
            S['check_image'](spec)
            system_check(spec)
            for image in (system,S['IMAGE']):
                cmd('e2fsck','-fn',str(image))
        unmount(holder)
        os.sync()
        S['clean_ext4'](data,spec['data'])
        state.unlink(missing_ok=True)
    print('KIRIN - Storage safely closed.',flush=True)


def report(exc):
    print('KIRIN STOP',type(exc).__name__,str(exc)[:90] if isinstance(exc,ValueError) else
          getattr(exc,'errno',''),flush=True)
    if isinstance(exc,sp.CalledProcessError):
        print('Step',exc.cmd[0],exc.returncode,(exc.stderr or b'')[-160:].decode(errors='replace'),flush=True)


if __name__=='__main__':
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    args = Path('/proc/cmdline').read_text().split()
    require(os.getpid()==1 and os.getuid()==0 and 'kirin_noble' in args and
            os.uname().machine=='aarch64','native pid1')
    if Path(sys.argv[0]).name=='shutdown':
        print('KIRIN - Closing storage. Keep power connected.',flush=True)
    else:
        try:
            boot()
        except Exception as exc:
            report(exc)
            if radio:
                try:
                    os.kill(radio,signal.SIGTERM)
                except ProcessLookupError:
                    pass
            time.sleep(12)
    while True:
        try:
            close()
            break
        except Exception as exc:
            report(exc)
            print('Shutdown paused. Keep power connected.',flush=True)
            time.sleep(15)
    libc.reboot(0x4321fedc if sys.argv[1]=='poweroff' else 0x01234567)
    while True:
        time.sleep(60)
