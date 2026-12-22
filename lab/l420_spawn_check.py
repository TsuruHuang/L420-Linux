"""Compare first-service execution in the diskless VM and on read-only Desktop media."""
import gzip
import subprocess as sp
import tempfile
from pathlib import Path

from lab import build, noble_check, remote
from scripts import noble_media as media
from scripts.boot_archive import members
from trial import l420_watch_build as watch, system_build as system


# Only log program identity and parent/child relationships from this isolated VM.
START = b"""
    import subprocess
    assert b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
    assert os.listdir('/sys/class/net') == ['lo']
    drives = [p for p in Path('/sys/class/block').iterdir() if p.name.startswith(('vd','sd','nvme'))]
    assert sorted(p.name for p in drives) == (['vda','vdb'] if 'noble_desktop_lab' in args else [])
    assert all((p/'ro').read_text().strip()=='1' for p in drives)
    trace = Path('/sys/kernel/tracing')
    subprocess.run(['mount','-t','tracefs','tracefs',str(trace)],check=True)
    (trace/'tracing_on').write_text('0')
    (trace/'trace').write_text('')
    for event in ('sched/sched_process_exec','sched/sched_process_fork'):
        (trace/'events'/event/'enable').write_text('1')
    (trace/'tracing_on').write_text('1')
"""

REPORT = b"""
    trace = Path('/sys/kernel/tracing')
    (trace/'tracing_on').write_text('0')
    rows = (trace/'trace').read_text().splitlines()
    child, = [re.search(r' pid=([0-9]+) ',line)[1] for line in rows
              if 'sched_process_exec: filename=/usr/bin/touch ' in line]
    for line in rows:
        if 'sched_process_fork: comm=systemd pid=1 ' in line and line.endswith('child_pid='+child):
            print('GUEST-PARENT systemd',flush=True)
        if 'sched_process_exec:' in line and ' pid='+child+' ' in line:
            path = line.split('filename=')[1].split()[0]
            if path.startswith('/proc/self/fd/'):
                path = os.readlink(path.replace('/proc/self/','/proc/1/'))
                print('GUEST-HANDLE',path,flush=True)
            else:
                print('GUEST-PATH',path,flush=True)
    for name in ('systemd','libc6'):
        rows=Path('/var/lib/dpkg/status').read_text().split('\\n\\n')
        row,=[r for r in rows if r.startswith('Package: '+name+'\\n')]
        print('GUEST-PACKAGE',name,re.search('^Version: (.+)$',row,re.M)[1],flush=True)
"""


def instrument():
    ram=members(watch.addon())[1]
    cpio=build.Cpio()
    for name,(mode,data) in ram.items():
        if name=='watch.py':
            data=system.replace(data,b'    if not os.fork():',START+b'    if not os.fork():')
            data=system.replace(data,b'    if not disposable():',REPORT+b'    if not disposable():')
            compile(data,'vm-only','exec')
        cpio.add(name,data,mode)
    cpio.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(cpio.raw),mtime=0)


def desktop(folder):
    media.signed()
    for name in media.LAYERS:
        media.verify(name,media.CACHE/name)
    # Use the same isolated media mounts as the desktop lab. Only tmpfs receives writes.
    prefix = (build.LAB/'noble_init.sh').read_bytes().replace(b'\r\n',b'\n')
    prefix,sep,_ = prefix.partition(b'if grep -qw noble_storage_lab')
    build.check(sep and b'echo NOBLE-LAYERS' in prefix,'desktop setup')
    early = prefix + b"""test "$(findmnt -nro FSTYPE -M /newroot)" = overlay
cd /newroot
chmod 000 usr/sbin/wpa_supplicant
cat /watch.service >etc/systemd/system/kirin-console.service
printf '%s\\n' '[Unit]' 'Description=Ubuntu trial' 'DefaultDependencies=no' 'Wants=kirin-console.service' >etc/systemd/system/kirin.target
cat /probe.py >probe.py
cd /
trap - EXIT
exec switch_root /newroot /usr/bin/python3 -ISBu /probe.py
"""
    probe = b"""import os, time, re, signal
from pathlib import Path
if __name__=='__main__':
    args = Path('/proc/cmdline').read_text().split()
    assert os.getpid()==1 and 'noble_desktop_lab' in args and 'systemd.unit=kirin.target' in args
""" + START + b"""
    if os.fork():
        os.execve('/sbin/init',['/sbin/init'],dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LANG='C.UTF-8'))
    os.setsid()
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    for _ in range(300):
        if Path('/run/child-ok').exists():
            break
        time.sleep(.1)
    assert Path('/run/child-ok').exists()
    print('KIRIN CHILD STARTED',flush=True)
""" + REPORT + b"""
    print('GUEST-DONE',flush=True)
"""
    compile(probe,'vm-only','exec')
    extra=build.Cpio()
    extra.add('probe.py',probe)
    extra.add('watch.service',members(watch.addon())[1]['watch.service'][1])
    extra.add('probe-init',early)
    extra.add('TRAILER!!!',mode=0)
    (folder/'lab.cpio').write_bytes(noble_check.fixture('!')+extra.raw)
    args=noble_check.command(False)
    args[args.index('-monitor')+1]='none'
    args[args.index('-serial')+1]='stdio'
    args[args.index('-append')+1]='console=ttyAMA0 loglevel=4 noble_desktop_lab rdinit=/probe-init '+watch.trial.FLAGS
    return args


def run(is_desktop=False):
    noble_check.verified_assets()
    build.check((build.CACHE/'l420-watch.txt').read_text()==watch.signature(),'observer version')
    with tempfile.TemporaryDirectory(dir=media.CACHE if is_desktop else build.CACHE,prefix='spawn-') as tmp:
        folder=Path(tmp)
        initrd=folder/'init.gz'
        args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
              '-m','3072','-no-user-config','-nodefaults','-nic','none','-monitor','none',
              '-display','none','-no-reboot','-serial','stdio','-kernel',build.CACHE/'generic.kernel',
              '-initrd',initrd,'-append','console=ttyAMA0 loglevel=4 '+watch.FLAGS]
        if is_desktop:
            args=desktop(folder)
        else:
            initrd.write_bytes(system.home.base()+instrument())
        log=folder/'console.log'
        with log.open('wb') as out,sp.Popen(args,cwd=folder,stdin=sp.PIPE,stdout=out,stderr=out) as q:
            try:
                remote.wait_for(q,log,b'GUEST-DONE' if is_desktop else b'KIRIN RAM ONLY',105)
                raw=log.read_text()
                for line in raw.splitlines():
                    if line.startswith(('GUEST-','KIRIN CHILD')):
                        print(line,flush=True)
                if not is_desktop:
                    q.stdin.write(b'\n')
                    q.stdin.flush()
                    build.check(q.wait(timeout=20)==0,'guest exit')
                build.check('KIRIN CHILD STARTED' in raw,'service completion')
                build.check([line for line in raw.splitlines() if line.startswith(
                    ('GUEST-PARENT','GUEST-HANDLE','GUEST-PATH'))]==[
                        'GUEST-PARENT systemd','GUEST-HANDLE /usr/lib/systemd/systemd-executor',
                        'GUEST-PATH /usr/bin/touch'],'service execution sequence')
            finally:
                if q.poll() is None:
                    q.kill()


if __name__=='__main__':
    run()
    run(True)
