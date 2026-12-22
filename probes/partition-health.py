"""Read-only Independent boot checks. No network queries, log contents or process arguments."""
from pathlib import Path
import os
import subprocess
import time

UNITS = ('systemd-networkd.service', 'systemd-networkd.socket', 'systemd-networkd-wait-online.service',
         'dbus-org.freedesktop.network1.service', 'networkd-dispatcher.service')
KEEP = ('kirin-lease.path','kirin-lease.service','NetworkManager.service')
WATCH = {'systemd-network','networkctl','networkd-dispat'}


def read(*argv):
    return subprocess.run(argv,stdin=subprocess.DEVNULL,capture_output=True,timeout=8,
                          env={'LC_ALL':'C','PATH':'/usr/sbin:/usr/bin:/sbin:/bin'}).stdout.decode().strip()


def check():
    if (os.getuid()!=1000 or 'kirin_partition' not in Path('/proc/cmdline').read_text().split() or
        read('findmnt','-nro','SOURCE,FSTYPE','-T','/')!='/dev/sdd8 ext4' or
        Path('/etc/kirin/partition-v1').read_bytes()!=b'jammy-independent-1\n'):
        raise SystemExit('Independent desktop only')
    print('Independent verified, shared home filesystem',os.stat('/').st_dev==Path.home().stat().st_dev)
    for name in UNITS+KEEP:
        path=Path('/etc/systemd/system')/name
        mask=path.is_symlink() and os.readlink(path)=='/dev/null'
        p=read('systemctl','show',name,'-p','LoadState,ActiveState,NRestarts,Result')
        print(name,'mask',mask,' '.join(p.splitlines()) if p else 'unknown')
    print('renderer limits present',{'LP_NUM_THREADS=3','GALLIUM_DRIVER=llvmpipe'}
          <= set(Path('/etc/environment').read_text().splitlines()))


def snapshot(proc):
    mem=next(int(row.split()[1])//1024 for row in (proc/'meminfo').read_text().splitlines()
             if row.startswith('MemAvailable:'))
    kills=next((int(row.split()[1]) for row in (proc/'vmstat').read_text().splitlines()
                if row.startswith('oom_kill ')),None)
    watched=0
    for item in proc.iterdir():
        if not item.name.isdecimal():
            continue
        try:
            if (item/'comm').read_text(errors='replace').strip() in WATCH:
                watched+=1
        except (FileNotFoundError,ProcessLookupError,PermissionError):
            continue
    return mem,kills,watched


if __name__=='__main__':
    check()
    for n in range(13):
        if n:
            time.sleep(5)
        print(n*5,'seconds, available MiB / OOM count / watched tasks',*snapshot(Path('/proc')),flush=True)
