"""One-time correction for the first Independent image. Invoked with the reviewed helper bytes."""
import os
from pathlib import Path
import stat
import subprocess
import tempfile

units = Path('/etc/systemd/system')
environment = Path('/etc/environment')
backup = Path('/etc/kirin/environment.before-networkd-v1')
tool = Path('/usr/local/bin/kssh')
original = ('systemd-networkd.service','systemd-networkd.socket','systemd-networkd-wait-online.service')
added = ('networkd-dispatcher.service','dbus-org.freedesktop.network1.service')
typo = units/'network-dispatcher.service'
render = b'GALLIUM_DRIVER=llvmpipe\nLP_NUM_THREADS=3\n'


def require(ok, name):
    if not ok:
        raise SystemExit('Stopped: '+name)


def call(*args, data=b''):
    result=subprocess.run(args, input=data, capture_output=True, timeout=25)
    require(result.returncode==0,Path(args[0]).name)
    return result.stdout.strip()


def masked(path):
    return path.is_symlink() and path.lstat().st_uid==0 and os.readlink(path)=='/dev/null'


def publish(path, raw, mode, prior=None):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.kirin-')
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(raw)
            f.flush()
            os.fchmod(f.fileno(),mode)
            os.fsync(f.fileno())
        require(Path(tmp).read_bytes()==raw,'staging')
        if prior is None:
            os.link(tmp,path)
        else:
            require(path==environment and path.read_bytes()==prior and not path.is_symlink(),'environment changed')
            os.replace(tmp,path)
            tmp=None
    finally:
        if tmp:
            os.unlink(tmp)
    require(path.read_bytes()==raw and path.stat().st_uid==0 and stat.S_IMODE(path.stat().st_mode)==mode,
            'readback')


def main(helper):
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',HOME='/root',LC_ALL='C')
    os.umask(0o077)
    require(os.getuid()==0 and 'kirin_partition' in Path('/proc/cmdline').read_text().split()
            and call('findmnt','-nro','SOURCE,FSTYPE','-M','/')==b'/dev/sdd8 ext4'
            and Path('/etc/kirin/partition-v1').read_bytes()==b'jammy-independent-1\n'
            and all(Path('/sys/class/block/sdd'+str(n)+'/ro').read_text().strip()=='1' for n in range(1,8)),
            'Independent only')
    for parent in (units,environment.parent,backup.parent,tool.parent):
        require(parent.resolve()==parent and parent.stat().st_uid==0 and not parent.stat().st_mode&0o022
                and parent.stat().st_dev==Path('/').stat().st_dev,'directory')
    require(all(masked(units/name) for name in original) and masked(typo) and
            len({(units/name).lstat().st_mtime_ns//10**9 for name in original+(typo.name,)})==1 and
            all(not os.path.lexists(d/typo.name) for d in (Path('/lib/systemd/system'),Path('/run/systemd/system'))),
            'original four masks')
    require(all(not os.path.lexists(p) for p in (tool,backup,units/added[0],units/added[1])), 'unexpected files')
    for name in original+added:
        require(call('systemctl','show','-p','ActiveState','--value',name) in (b'failed',b'inactive'), 'still active')
    s=environment.lstat()
    require(stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o644 and s.st_nlink==1 and
            s.st_uid==s.st_gid==0 and s.st_size<2048,'environment permissions')
    raw=environment.read_bytes()
    require(raw.endswith(b'\n') and b'LIBGL_ALWAYS_SOFTWARE=1' in raw.splitlines() and
            all(line.startswith((b'PATH=',b'LIBGL_ALWAYS_SOFTWARE=')) for line in raw.splitlines() if line.strip()),
            'custom environment')
    call('dash','-n',data=helper)
    call('cmp','-s','/etc/kirin/authorized_keys','/run/initramfs/etc/kirin/authorized_keys')
    call('/usr/sbin/sshd','-t','-f','/run/initramfs/etc/kirin/ssh-local.conf')
    require(call('systemctl','show','-p','LoadState','--value','ssh.service')==b'masked','unexpected ssh service')
    print('Independent preconditions OK',flush=True)
    publish(backup,raw,0o600)
    # Preserve the mistyped mask itself and correct its name without replacing any file.
    os.link(typo,units/added[0],follow_symlinks=False)
    require(masked(units/added[0]) and typo.lstat().st_ino==(units/added[0]).lstat().st_ino,'mask')
    typo.unlink()
    (units/added[1]).symlink_to('/dev/null')
    call('systemctl','daemon-reload')
    for name in original+added:
        require(masked(units/name) and call('systemctl','show','-p','LoadState','--value',name)==b'masked',
                'network mask '+name)
        if call('systemctl','show','-p','ActiveState','--value',name)==b'failed':
            call('systemctl','reset-failed',name)
    print('Five masks verified',flush=True)
    publish(environment,raw+render,0o644,raw)
    publish(tool,helper,0o755)
    call('dash','-n',str(tool))
    require(b'configuration OK' in call(str(tool),'--check'),'SSH self-test')
    os.sync()
    print('Independent repair verified',flush=True)
