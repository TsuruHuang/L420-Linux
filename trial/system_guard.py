"""One read-only rehearsal. Only the disposable RAM copies ever become writable."""
import ctypes
import os
from pathlib import Path
import re
import runpy
import select
import signal
import sys
import time

v2=runpy.run_path('/usr/local/sbin/kirin-system-base')
S=v2['S']
spec,require,cmd=v2['spec'],v2['require'],v2['cmd']
root=v2['root']
holder=S['HOLDER']
scratch=S['ROOT']/'copies'
home=S['HOME']
libc=ctypes.CDLL(None,use_errno=True)


def copy_to_ram():
    data=S['check_layout'](spec)
    S['ROOT'].mkdir(mode=0o700)
    scratch.mkdir(mode=0o700)
    holder.mkdir(mode=0o700)
    cmd('mount','-t','tmpfs','-o','size=4G,mode=700,nosuid,nodev,noexec','tmpfs',str(scratch))
    require(scratch.is_mount() and cmd('findmnt','-nro','FSTYPE','-M',str(scratch))=='tmpfs','RAM')
    cmd('mount','-t','ext4','-o','ro,noload,nodev,noexec,nosuid,noatime',str(data),str(holder))
    try:
        require(os.statvfs(holder).f_flag & os.ST_RDONLY,'read-only data')
        S['check_image'](spec)
        v2['check_system'](spec)
        copy=runpy.run_path('/usr/local/sbin/kirin-copy')['copy_extents']
        for source in (S['IMAGE'],v2['system']):
            print('KIRIN TEST - Copying to RAM:',source.name,flush=True)
            with source.open('rb') as src,(scratch/source.name).open('x+b') as dst:
                copy(src.fileno(),dst.fileno(),source.stat().st_size)
    finally:
        cmd('umount',str(holder))
    require(not holder.is_mount() and S['check_layout'](spec)==data,'holder still open')
    print('KIRIN TEST - Data released. All changes are temporary.',flush=True)


def check_copy(name):
    path=scratch/(name+'.img')
    require(scratch.is_mount() and path.stat().st_dev==scratch.stat().st_dev and
            cmd('findmnt','-nro','FSTYPE','-M',str(scratch))=='tmpfs','RAM image')
    S['clean_ext4'](path,spec[name])
    cmd('e2fsck','-f','-n',str(path))
    return path


def attach(name,target):
    loop=cmd('losetup','--find','--show',str(check_copy(name)))
    require(re.fullmatch(r'/dev/loop[0-9]+',loop),'loop')
    cmd('mount','-t','ext4','-o','rw,nosuid,nodev,noatime,errors=remount-ro',loop,str(target))
    require(target.is_mount() and cmd('findmnt','-nro','SOURCE','-M',str(target))==loop,'mount')
    return loop


def session(tty,system_loop,home_loop):
    # PID 1 stays in RAM. Only the session gets a different tree of mounts.
    require(libc.unshare(0x00020000)==0,'mount namespace')
    cmd('mount','--make-rprivate','/')
    for sub in ('dev','proc','sys','home','home/ubuntu','run','tmp','.kirin-ram','.kirin-ram/base'):
        p=root/sub
        require(p.resolve()==p and p.is_dir() and p.stat().st_uid==0 and not p.stat().st_mode & 0o022,
                'mount point')
    require((root/'.kirin-ram').stat().st_mode & 0o777==0o700,'private root')
    for name in ('dev','sys','proc','home/ubuntu'):
        cmd('mount','--bind','/'+name,str(root/name))
    for name,options in [('run','mode=755,size=128M'),('tmp','mode=1777,size=1G')]:
        cmd('mount','-t','tmpfs','-o',options+',nodev,nosuid','tmpfs',str(root/name))
    require((root/'etc/kirin/system-id').read_text().strip()==spec['system'] and
            (root/'etc/kirin/initialized').is_file(),'expected initialized system')
    console=root/'usr/local/bin/kirin-console'
    require(console.resolve()==console and console.is_file() and console.stat().st_nlink==1,'console')
    body=console.read_bytes()
    msg=b'System files persist too. /tmp and /run are temporary.'
    require(msg in body,'unexpected console')
    console.write_bytes(body.replace(msg,b'RAM TEST - NO files will be saved.').replace(
        b'/home/ubuntu is persistent.',b'Temporary home.'))
    # enter() checks both devices, the boot marker and installed package again after pivot.
    enter=v2['enter']
    enter.__globals__['loop']=system_loop
    v2['volume'].loop=home_loop
    enter(tty)


def release(target,loop):
    if libc.umount2(os.fsencode(target),0)!=0:
        raise OSError(ctypes.get_errno(),'unmount '+str(target))
    backing=Path('/sys/class/block')/Path(loop).name/'loop/backing_file'
    if backing.exists():
        cmd('losetup','-d',loop)
    for _ in range(50):
        if not backing.exists():
            return
        time.sleep(.1)
    raise RuntimeError('loop busy '+str(target))


def main(tty):
    require(os.getpid()==1 and os.getuid()==0 and tty in ('tty1','ttyAMA0') and
            'kirin_system' in Path('/proc/cmdline').read_text().split() and
            cmd('findmnt','-nro','FSTYPE','/')=='tmpfs' and
            not any(line.startswith('/dev/') for line in Path('/proc/mounts').read_text().splitlines()),
            'dedicated boot only')
    print('KIRIN INPUT - ENTER within 90 seconds. RAM TEST ONLY.',flush=True)
    with open('/dev/'+tty,'rb',buffering=0) as console:
        require(select.select([console],[],[],90)[0] and console.readline(16)==b'\n','input timeout')
    cmd('mount','--make-rprivate','/')
    root.mkdir(mode=0o700)
    copy_to_ram()
    home_loop=attach('home',home)
    system_loop=attach('system',root)
    require(home.stat().st_uid==1000 and root.stat().st_uid==0 and not root.stat().st_mode & 0o022,'owners')
    pid=os.fork()
    if pid==0:
        try:
            session(tty,system_loop,home_loop)
        except BaseException as e:
            v2['report']('KIRIN SESSION FAIL',e)
            os._exit(1)
        os._exit(0)
    while True:
        child,status=os.waitpid(-1,0)
        if child==pid:
            break
    v2['drain']()
    require(cmd('findmnt','-nro','FSTYPE','/')=='tmpfs','supervisor moved')
    release(root,system_loop)
    release(home,home_loop)
    for name in ('system','home'):
        check_copy(name)
    require(status==0,'session failed')
    print('KIRIN TEST PASS - Both RAM copies closed cleanly.',flush=True)


if __name__=='__main__':
    if os.getpid()!=1 or os.getuid()!=0:
        raise SystemExit('PID 1 only')
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    try:
        main(sys.argv[1])
    except Exception as exc:
        v2['report']('KIRIN TEST FAIL',exc)
    print('RAM test finished. Let UOS start.',flush=True)
    time.sleep(6 if spec['disk']=='vda' else 25)
    libc.reboot(0x01234567)
    while True:
        time.sleep(60)
