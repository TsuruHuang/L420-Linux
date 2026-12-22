"""PID 1 for two native ext4 volumes. Return to RAM to close them on local exit."""
import ctypes
import json
import os
from pathlib import Path
import re
import runpy
import select
import signal
import stat
import subprocess
import sys
import time

S=runpy.run_path('/usr/local/sbin/kirin-home')
T=runpy.run_path('/usr/local/sbin/kirin-init',init_globals={'libc':ctypes.CDLL(None,use_errno=True)})
require,cmd=S['require'],S['command']
system=S['IMAGE'].with_name('system.img')
root=Path('/sysroot')
rescue=Path('/.kirin-ram/base')
volume=S['Volume']()
spec=json.loads(Path('/etc/kirin/home.json').read_text())
mounts=[]
loop=None
active=False


def check_system(cfg):
    info=system.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==info.st_gid==0
            and stat.S_IMODE(info.st_mode)==0o600 and info.st_dev==system.parent.stat().st_dev
            and info.st_size==cfg['system_size'] and info.st_blocks*512>=info.st_size,'system file')
    require(len({cfg[k] for k in ('home','system','swap','data')})==4,'duplicate identity')
    S['clean_ext4'](system,cfg['system'])


def mount(target,*args):
    cmd('mount',*args,str(target))
    mounts.append(target)


def prepare():
    global loop
    require(cmd('findmnt','-nro','FSTYPE','/')=='tmpfs' and
            not any(line.startswith('/dev/') for line in Path('/proc/mounts').read_text().splitlines()),
            'unexpected session')
    require('kirin_system' in Path('/proc/cmdline').read_text().split(),'flags')
    root.mkdir(mode=0o700)
    cmd('mount','--make-rprivate','/')
    volume.start(check_system,system)
    loop=cmd('losetup','--find','--show',str(system))
    require(re.fullmatch(r'/dev/loop[0-9]+',loop) and loop!=volume.loop,'loop')
    mount(root,'-t','ext4','-o','rw,nosuid,nodev,noatime,errors=remount-ro',loop)
    require(root.stat().st_uid==0 and not root.stat().st_mode & 0o022,'root owner')
    if {p.name for p in root.iterdir()}=={'lost+found'}:
        print('KIRIN SYSTEM - First start. Copying Ubuntu. Keep power connected.',flush=True)
        skip={'dev','proc','sys','sysroot','run','tmp','home'}
        cmd('cp','-ax','--',*(str(p) for p in Path('/').iterdir() if p.name not in skip),str(root))
        for name in skip-{'sysroot'}:
            (root/name).mkdir(mode=0o755)
        (root/'home/ubuntu').mkdir(mode=0o700)
        (root/'.kirin-ram').mkdir(mode=0o700)
        (root/'.kirin-ram/base').mkdir(mode=0o700)
        (root/'etc/kirin/system-id').write_text(spec['system']+'\n')
    require((root/'etc/kirin/system-id').read_text().strip()==spec['system'],'system marker')
    for sub in ('dev','proc','sys','home','home/ubuntu','run','tmp','.kirin-ram','.kirin-ram/base'):
        p=root/sub
        require(p.resolve()==p and p.is_dir() and p.stat().st_uid==0 and
                not p.stat().st_mode & 0o022,'mount point')
    require(stat.S_IMODE((root/'.kirin-ram').stat().st_mode)==0o700,'rescue permissions')
    for name in ('dev','sys','proc','home/ubuntu'):
        mount(root/name,'--bind','/'+name)
    mount(root/'run','-t','tmpfs','-o','mode=755,nodev,nosuid,size=128M','tmpfs')
    mount(root/'tmp','-t','tmpfs','-o','mode=1777,nodev,nosuid,size=1G','tmpfs')
    os.sync()


def enter(tty):
    global active
    cmd('pivot_root',str(root),str(root/'.kirin-ram/base'))
    active=True
    os.chdir('/')
    require(cmd('findmnt','-nro','SOURCE','/')==loop and
            cmd('findmnt','-nro','SOURCE','-M','/home/ubuntu')==volume.loop,'root mapping')
    stamp=Path('/etc/kirin/initialized')
    if not stamp.exists():
        print('KIRIN SYSTEM - Installing offline test package.',flush=True)
        cmd('dpkg','--no-triggers','--install',str(rescue/'run/less.deb'))
        cmd('dpkg','--triggers-only','--pending')
        cmd('ssh-keygen','-q','-t','ed25519','-N','','-C','kirin-system','-f','/etc/kirin/host')
        stamp.write_text(Path('/proc/sys/kernel/random/boot_id').read_text())
        os.sync()
        phase='installed'
    else:
        require(stamp.read_text()!=Path('/proc/sys/kernel/random/boot_id').read_text(),'same boot')
        phase='recovered'
    require('Status: install ok installed' in cmd('dpkg-query','-s','less').splitlines() and
            cmd('less','--version').startswith('less 590') and not cmd('dpkg','--audit'),'package')
    require(stat.S_IMODE(Path('/etc/kirin/host').stat().st_mode)==0o600,'key mode')
    for name in ('home','system'):
        Path('/run/kirin-'+name+'-ready').write_text(phase+'\n')
    print('KIRIN SYSTEM - ext4 root and home. Package '+phase+'.',flush=True)
    T['interactive'](tty)


def drain():
    # Only the dedicated boot's PID 1 may stop its userspace. Privilege-separated
    # network helpers may have their own root and orphaned children.
    require(os.getpid()==1 and os.getuid()==0 and
            'kirin_system' in Path('/proc/cmdline').read_text().split(),'shutdown context')
    for sig in (signal.SIGTERM,signal.SIGKILL,signal.SIGKILL):
        for p in Path('/proc').glob('[0-9]*'):
            try:
                if p.name!='1' and (p/'exe').exists():
                    os.kill(int(p.name),sig)
            except (ProcessLookupError,FileNotFoundError):
                pass
        time.sleep(.6)
        try:
            while os.waitpid(-1,os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            pass
    os.sync()


def stop():
    global active
    if not active:
        return
    drain()
    cmd('pivot_root',str(rescue),str(rescue/'sysroot'))
    active=False
    os.chdir('/')


def close():
    global loop
    stop()
    while mounts:
        p=mounts[-1]
        if p==root/'dev' and (p/'pts').is_mount():
            cmd('umount',str(p/'pts'))
        cmd('umount',str(p))
        mounts.pop()
    if loop:
        backing=Path('/sys/class/block')/Path(loop).name/'loop/backing_file'
        if backing.exists():
            cmd('losetup','-d',loop)
        for _ in range(50):
            if not backing.exists():
                break
            time.sleep(.1)
        require(not backing.exists(),'loop busy')
        loop=None
    volume.close()


def report(prefix,exc):
    print(prefix,type(exc).__name__,str(exc.cmd[0]) if isinstance(exc,subprocess.CalledProcessError)
          else str(exc)[:85],flush=True)
    if isinstance(exc,subprocess.CalledProcessError) and exc.cmd[0]=='umount':
        print('Still mounted:',exc.cmd[-1], 'status',exc.returncode,flush=True)
    if isinstance(exc,subprocess.CalledProcessError) and spec['disk']=='vda':
        print(exc.stderr[-500:],flush=True)


if __name__=='__main__':
    require(os.getpid()==1 and os.getuid()==0,'PID 1 only')
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    try:
        tty=sys.argv[1]
        require(tty in ('tty1','ttyAMA0'),'tty')
        print('KIRIN INPUT - ENTER within 90 seconds for Ubuntu System.',flush=True)
        with open('/dev/'+tty,'rb',buffering=0) as console:
            require(select.select([console],[],[],90)[0] and console.readline(16)==b'\n','input timeout')
        prepare()
        enter(tty)
    except Exception as e:
        report('KIRIN STOP:',e)
    while True:
        try:
            close()
            break
        except Exception as e:
            report('Shutdown paused. Retrying safe unmount.',e)
            if volume.writable and not active:
                try:
                    drain()
                except Exception as retry:
                    report('Could not stop remaining helpers.',retry)
            time.sleep(5)
    time.sleep(6)
    ctypes.CDLL(None).reboot(0x01234567)
    while True:
        time.sleep(60)
