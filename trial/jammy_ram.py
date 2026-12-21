"""PID 1 and shutdown in the private network RAM root. No persistent Ubuntu volumes."""
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import stat
import subprocess as sp
import sys
import time

guard = runpy.run_path('/layout.py')
check, cmd = guard['require'], guard['command']
cfg = json.loads(Path('/etc/kirin/preview.json').read_bytes())
libc = ctypes.CDLL(None, use_errno=True)
holder = Path('/preview-source')
ram = Path('/preview-ram')
root = Path('/preview-root')
args = Path('/proc/cmdline').read_text().split()


def protect():
    data = guard['check_layout'](cfg)
    check(len(cfg['parts']) == 7 and not any(line.startswith('/dev/') for line in
          Path('/proc/mounts').read_text().splitlines()), 'unexpected mounts')
    for n in ['', *map(str, range(1, 8))]:
        name = cfg['disk']+n
        with open('/dev/'+name, 'rb', buffering=0) as f:
            fcntl.ioctl(f, 0x125d, (1).to_bytes(4, 'little'))
        check((Path('/sys/class/block')/name/'ro').read_text().strip() == '1', 'block guard')
    return data


def load(data):
    holder.mkdir(mode=0o700)
    cmd('mount','-t','ext4','-o','ro,noload,nodev,nosuid,noexec,noatime',str(data),str(holder))
    try:
        anchor = holder/'root'
        private = anchor/'.kirin-jammy-ram'
        check(anchor.lstat().st_ino == cfg['anchor'], 'anchor')
        for d in (anchor, private):
            info = d.lstat()
            check(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
                  and info.st_dev == holder.stat().st_dev and info.st_uid == info.st_gid == 0, 'directory')
        src = private/'jammy.squashfs'
        st = src.lstat()
        check(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and st.st_nlink == 1
              and st.st_dev == holder.stat().st_dev and st.st_uid == st.st_gid == 0
              and st.st_size == cfg['bytes'], 'media')
        print('KIRIN - Checking Ubuntu 22.04 in RAM.', flush=True)
        digest = hashlib.sha256()
        with src.open('rb') as inp, (ram/'image').open('xb') as out:
            while block := inp.read(4 << 20):
                digest.update(block)
                out.write(block)
        check(digest.hexdigest() == cfg['sha256'], 'media digest')
    finally:
        cmd('umount',str(holder))
    check(guard['check_layout'](cfg) == data and not holder.is_mount(), 'release')
    print('KIRIN - Data unmounted. RAM ONLY.', flush=True)


def radio():
    pid = os.fork()
    if pid:
        for _ in range(200):
            if Path('/run/kirin-radio').is_socket() or os.waitpid(pid,os.WNOHANG)[0]:
                break
            time.sleep(.2)
        return
    try:
        os.setsid()
        os.umask(0o077)
        check(libc.unshare(0x20000) == 0, 'radio isolation')
        cmd('mount','--make-rprivate','/')
        check(not holder.is_mount() and not ram.exists(), 'radio mounts')
        os.environ.clear()
        os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
        Path('/run/kirin-ssh').mkdir(mode=0o700)
        runpy.run_path('/radio.py')['radio']()
        if Path('/sys/class/net/wlan0').exists():
            signal.pause()
    except BaseException as exc:
        print('KIRIN - Radio unavailable',type(exc).__name__,flush=True)
    os._exit(0)


def configure():
    def write(name, data):
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.write_text(data)
        path.chmod(0o644)

    def link(name, target):
        p = root/'etc/systemd/system'/name
        p.unlink(missing_ok=True)
        p.symlink_to(target)

    def inside(*argv):
        cmd('chroot',str(root),*argv)

    check('VERSION_ID="22.04"' in (root/'usr/lib/os-release').read_text().splitlines() and
          not os.access(root/'usr/sbin/wpa_supplicant', os.X_OK) and
          not (root/'etc/machine-id').exists(), 'unexpected system')
    write('etc/hostname','jammy-ram\n')
    write('etc/hosts','127.0.0.1 localhost\n127.0.1.1 jammy-ram\n')
    for name in ('machine-id','fstab','crypttab','cloud/cloud-init.disabled'):
        write('etc/'+name,'')
    for unit in (
        'wpa_supplicant.service wpa_supplicant@.service wpa_supplicant-wired@.service '
        'wpa_supplicant-nl80211@.service dbus-fi.w1.wpa_supplicant1.service '
        'udisks2.service fwupd.service fwupd-refresh.timer lvm2-monitor.service '
        'lvm2-pvscan@.service mdmonitor.service fstrim.timer swap.target swapfile.swap mkswap.service '
        'systemd-hibernate-resume@.service sleep.target suspend.target hibernate.target '
        'hybrid-sleep.target suspend-then-hibernate.target ssh.service ssh.socket '
        'NetworkManager-wait-online.service systemd-timesyncd.service apt-daily.timer '
        'apt-daily-upgrade.timer multipathd.service multipathd.socket snapd.service snapd.socket '
        'snapd.seeded.service snapd.autoimport.service pollinate.service').split():
        link(unit,'/dev/null')
    link('default.target','/lib/systemd/system/graphical.target')
    link('display-manager.service','/lib/systemd/system/gdm.service')
    write('etc/NetworkManager/conf.d/99-kirin.conf',
          '[keyfile]\nunmanaged-devices=*\n[connectivity]\nenabled=false\n')
    # The RAM preview has no firmware updater. Leave the vendor I2C stack alone.
    write('etc/modules-load.d/fwupd-i2c.conf','# No firmware updates during preview.\n')
    write('etc/systemd/logind.conf.d/90-kirin.conf',
          '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleSuspendKey=ignore\n')
    write('etc/udev/rules.d/99-kirin-storage.rules',
          'SUBSYSTEM=="block", ENV{UDISKS_IGNORE}="1", ENV{SYSTEMD_READY}="0"\n')
    write('etc/gdm3/custom.conf','[daemon]\nWaylandEnable=false\nAutomaticLoginEnable=True\nAutomaticLogin=ubuntu\n')
    with (root/'etc/environment').open('a') as f:
        f.write('\nLIBGL_ALWAYS_SOFTWARE=1\n')
    cmd('mount','--bind','/dev',str(root/'dev'))
    cmd('mount','-t','proc','proc',str(root/'proc'))
    try:
        inside('/usr/bin/test','-x','/sbin/init')
        inside('/usr/bin/dpkg-statoverride','--update','--add','root','root','000','/sbin/wpa_supplicant')
        inside('/usr/sbin/useradd','-m','-u','1000','-U','-s','/bin/bash','-c','Ubuntu RAM','ubuntu')
        check(not os.access(root/'usr/sbin/wpa_supplicant',os.X_OK), 'radio guard')
        shutil.copytree('/payload', root, dirs_exist_ok=True)
        shutil.copytree('/vendor',root/'vendor',symlinks=True)
    finally:
        cmd('umount',str(root/'proc'))
        cmd('umount',str(root/'dev'))


def boot():
    check(sys.argv[1] in ('tty1','ttyAMA0') and cmd('findmnt','-nro','FSTYPE','/')=='tmpfs',
          'wrong entry')
    cmd('mount','--make-rprivate','/')
    data = protect()
    radio()
    ram.mkdir(mode=0o700)
    cmd('mount','-t','tmpfs','-o','size=4096M,mode=700','tmpfs',str(ram))
    load(data)
    for p in (ram/'lower',ram/'upper',ram/'work',root):
        p.mkdir()
    cmd('mount','-t','squashfs','-o','loop,ro,nodev,nosuid',str(ram/'image'),str(ram/'lower'))
    cmd('mount','-t','overlay','-o',f'lowerdir={ram}/lower,upperdir={ram}/upper,workdir={ram}/work',
        'overlay',str(root))
    cmd('umount',str(ram/'lower'))
    # Both the loop file and overlay upper are still in use until shutdown.
    configure()
    cmd('mount','-t','tmpfs','-o','mode=755,nosuid,nodev','tmpfs',str(root/'run'))
    (root/'run/initramfs').mkdir(mode=0o700)
    if Path('/run/kirin-radio').is_socket():
        endpoint = root/'run/kirin-radio'
        endpoint.touch()
        cmd('mount','--bind','/run/kirin-radio',str(endpoint))
        print('KIRIN - Isolated Wi-Fi ready.',flush=True)
    Path('/oldroot').mkdir(mode=0o700)
    os.chmod('/',0o700)
    print('KIRIN - Starting Ubuntu 22.04 desktop in RAM.',flush=True)
    os.chdir(root)
    moved = []
    try:
        for name in (b'dev',b'sys',b'proc'):
            check(libc.mount(b'/'+name,name,None,8192,None)==0,'move virtual filesystem')
            moved.append(name)
        check(libc.syscall(41,b'.',b'run/initramfs')==0,'pivot root')
    except Exception:
        for name in reversed(moved):
            libc.mount(name,b'/'+name,None,8192,None)
        os.chdir('/')
        raise
    os.chdir('/')
    os.execve('/sbin/init',['/sbin/init'],dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LANG='C.UTF-8'))


if __name__ == '__main__':
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    check(os.getpid()==1 and os.getuid()==0 and os.uname().machine=='aarch64' and
          'kirin_jammy_ram' in args,'native pid1')
    try:
        if Path(sys.argv[0]).name=='shutdown':
            check(cmd('findmnt','-nro','FSTYPE','-M','/oldroot') == 'overlay', 'outgoing root')
            nested = Path('/oldroot/run/initramfs/preview-ram')
            if nested.is_mount() and not ram.is_mount():
                check(cmd('findmnt','-nro','FSTYPE','-M',str(nested)) == 'tmpfs', 'RAM mount')
                cmd('mount','--make-rprivate','/')
                cmd('mount','--move',str(nested),str(ram))
            cmd('umount','--recursive','/oldroot')
            if ram.is_mount():
                for _ in range(60):
                    try:
                        cmd('umount',str(ram))
                        break
                    except sp.CalledProcessError:
                        time.sleep(.25)
                check(not ram.is_mount(), 'RAM still busy')
            check(not holder.is_mount() and len(Path('/proc/swaps').read_text().splitlines())==1,'storage')
            print('KIRIN - RAM desktop closed.',flush=True)
            if sys.argv[1]=='poweroff':
                libc.reboot(0x4321fedc)
        else:
            boot()
    except Exception as exc:
        print('KIRIN STOP',type(exc).__name__,str(exc)[:90] if isinstance(exc,ValueError) else
              getattr(exc,'errno',''),flush=True)
        if isinstance(exc,sp.CalledProcessError):
            print('Step',exc.cmd[0],exc.returncode,(exc.stderr or b'')[-170:].decode(errors='replace'),flush=True)
    print('KIRIN RAM ONLY. Confirm before ENTER to restart.',flush=True)
    tty = 'ttyAMA0' if 'console=ttyAMA0' in args else 'tty1'
    with open('/dev/'+tty,'rb',buffering=0) as console:
        while True:
            if console.read(1) in (b'\n',b'\r'):
                libc.reboot(0x01234567)
            time.sleep(1)
