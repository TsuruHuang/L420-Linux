"""Offline ARM64 helper regression on the old Ubuntu RAM base. No disk or NIC."""
import subprocess
import tempfile
from pathlib import Path

from lab import build
from scripts import daily_codex as cli
from trial import home_build


INIT=br'''
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(/bin/busybox ls /sys/class/net)" = lo
tar --numeric-owner --warning=no-timestamp -xpf /network.tar -C /newroot
mkdir -p /newroot/home/ubuntu/bin/kirin-tools-v1 /newroot/run/user/1000
tar --warning=no-timestamp -xpf /kit.tar -C /newroot/home/ubuntu/bin/kirin-tools-v1
/bin/busybox cp /kc /newroot/home/ubuntu/bin/kc
/bin/busybox cp /run-tests /newroot/run-tests
for name in dev sys proc; do
    mkdir -p /newroot/$name
    mount -o move /$name /newroot/$name
done
mount -t tmpfs -o size=672M,mode=700,uid=1000,gid=1000,nosuid,nodev tmpfs /newroot/run/user/1000
mount -t tmpfs -o size=512M,mode=1777,nosuid,nodev tmpfs /newroot/tmp
trap - EXIT
exec switch_root /newroot /usr/bin/python3 -ISBu /run-tests
'''

TEST=br'''
import os,runpy,time,subprocess,ctypes
from pathlib import Path
assert os.getpid()==1 and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
pid=os.fork()
if pid:
    if os.waitpid(pid,0)[1]==0:
        print('KC-DONE')
    ctypes.CDLL(None).reboot(0x01234567)
    raise SystemExit(1)
home=Path('/home/ubuntu')
for p in [home,*home.rglob('*')]:
    os.chown(p,1000,1000,follow_symlinks=False)
os.setgroups([])
os.setgid(1000)
os.setuid(1000)
os.environ['HOME']=str(home)
os.chdir(home)
path=home/'bin/kc'
t=runpy.run_path(str(path))
execve=os.execve
try:
    os.execve=lambda *args:time.sleep(30)
    assert t['trial'](home,'/bin/true',[],b'',2)=='exec-wait'
finally:
    os.execve=execve
assert t['trial'](home,'/bin/sleep',['25'],b'',2)=='app-wait'
print('KC-BOUNDS')
check=subprocess.run([path],timeout=100)
for label in ('ram','home'):
    subprocess.run([path,label,'--version'],check=True,timeout=30)
    assert subprocess.check_output([path,label,'sandbox','--','python3','-c','print(6*7)'],timeout=45).strip()==b'42'
    print('KC-CALC',label)
check.check_returncode()
'''


def run(raw=None, init=INIT, test=TEST, marker=b'KC-CALC home'):
    import gzip
    if raw is None:
        raw=cli.launcher()
    kit=(cli.tools.toolkit.CACHE/'codex.tgz').read_bytes()
    build.check(cli.digest(kit)==cli.tools.toolkit.CODEX_SHA,'archive')
    early=(home_build.HERE/'early.sh').read_bytes().replace(b'\r\n',b'\n').split(b'test -x /newroot/sbin/init')[0]
    c=build.Cpio()
    c.add('start-test',early.replace(b'size=1200M',b'size=2200M')+init)
    c.add('kc',raw)
    c.add('run-tests',test)
    c.add('kit.tar',gzip.decompress(kit))
    c.add('TRAILER!!!',mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE) as folder:
        with (Path(folder)/'cli.cpio').open('xb') as f:
            f.write(home_build.base())
            f.write(c.raw)
        cmd=[build.QEMU,'-machine','virt,gic-version=3','-cpu','max','-smp','2','-m','4096',
             '-no-user-config','-nodefaults','-nic','none','-monitor','none','-display','none',
             '-no-reboot','-serial','stdio','-kernel',build.CACHE/'generic.kernel','-initrd','cli.cpio',
             '-append','console=ttyAMA0 loglevel=4 noresume kirin_daily kirin_ram_trial rdinit=/start-test']
        result=subprocess.run(cmd,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=220)
        print(result.stdout[-1100:].decode(errors='replace'),flush=True)
        build.check(result.returncode==0 and b'KC-DONE' in result.stdout and marker in result.stdout,'CLI checks')
        print('Tested',cli.digest(raw))


if __name__=='__main__':
    run()
