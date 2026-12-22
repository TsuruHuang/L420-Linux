"""Read-only Jammy image, emulated DHCP, no host forwarding or external requests."""
import subprocess
import sys
import tempfile
from pathlib import Path

from lab import build, factory_jammy
from scripts import kirin_packages as pkg
from trial import factory_boot


INIT = br"""#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo NETWORK-LAB-FAIL; poweroff -f' EXIT
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = "$(printf 'eth0\neth1\nlo')"
test "$(basename "$(readlink /sys/class/net/eth0/device/driver)")" = virtio_net
test "$(blockdev --getro /dev/vda)" = 1
mount -t squashfs -o ro /dev/vda /lower
for d in sys proc dev; do mount --bind /$d /lower/$d; done
mount -t tmpfs tmpfs /lower/run
mkdir -p /lower/run/initramfs/run/kirin-ssh
cp /lease /online.py /exercise.py /busybox /lower/run/
echo '{"mode":"dhcp"}' > /lower/run/online.json
/bin/busybox ip link set eth0 name wlan0
/bin/busybox ip link set wlan0 up
/bin/busybox ip link set eth1 up
/bin/busybox ip addr add 10.0.2.1/32 dev eth1
: >/lower/run/leases
cat >/lower/run/dhcp.conf <<'END'
interface eth1
max_leases 6
start 10.0.2.15
end 10.0.2.20
lease_file /run/leases
pidfile /run/server.pid
option subnet 255.255.255.0
option router 10.0.2.2
option dns 10.0.2.3
END
/bin/busybox chroot /lower /run/busybox udhcpd -f /run/dhcp.conf &
sleep 1
/bin/busybox chroot /lower /usr/bin/python3 -ISBu /run/exercise.py
echo NETWORK-LAB-PASS
trap - EXIT
exec poweroff -f
"""

EXERCISE = br"""
import json, runpy, subprocess, time
from pathlib import Path
from unittest.mock import patch

lease=runpy.run_path('/run/lease')
online=runpy.run_path('/run/online.py')
want=lease['WANT']
want.touch()
assert lease['AUTO']
p=subprocess.Popen(['/usr/bin/python3','-ISB','/run/lease'])
try:
    for _ in range(120):
        result=lease['RESULT']
        if result.exists() and result.read_text()=='bound':
            break
        time.sleep(.25)
    else:
        raise RuntimeError(result.read_text() if result.exists() else 'no lease')
    params=online['eligible']({'mode':'dhcp'})
    assert params==('10.0.2.2',['10.0.2.3']),params
    # The chroot has no systemd bus. Model only the DNS service, run real ip commands.
    settings={'dns':'','default-route':'no'}
    def runner(*args):
        if args[0]!=online['DNS']:
            return online['run'](*args)
        if len(args)>3:
            settings[args[1]]=' '.join(args[3:])
        return 'Link: '+settings[args[1]]
    def routes():
        return json.loads(online['run'](online['IP'],'-j','-4','route','show','default'))
    with patch.dict(online['automatic'].__globals__,run=runner):
        for _ in range(2):
            online['automatic'](True)
            assert settings=={'dns':'10.0.2.3','default-route':'yes'}
            assert len(routes())==1 and online['route_matches'](routes()[0],params[0])
        want.unlink()
        online['automatic'](True)
        assert not routes() and settings=={'dns':'','default-route':'no'}
finally:
    want.unlink(missing_ok=True)
    assert p.wait(timeout=15)==0
assert not lease['APPLIED'].exists()
"""


def run(image, expected=factory_jammy.ORIGINAL):
    media=factory_jammy.verify_media(image, expected)
    _,busy=factory_boot.bootstrap(factory_boot.build.IMAGE)
    wifi=pkg.components()['wifi']
    lease=wifi[pkg.LIB+'lease'][1]
    # Substitute only the paths and the hardware boot guard for the disposable chroot.
    lease=lease.replace(b'/usr/local/lib/kirin/busybox',b'/run/busybox')
    lease=lease.replace(b'/usr/local/lib/kirin/lease',b'/run/lease')
    lease=lease.replace(b'/etc/kirin/online.json',b'/run/online.json')
    lease=lease[:lease.index(b'    if (os.geteuid()')] + lease[lease.index(b'    try:\n        if len(sys.argv)'):]
    init=build.Cpio()
    for name,data in [('net-test',INIT),('exercise.py',EXERCISE),('lease',lease),
                      ('online.py',wifi[pkg.LIB+'online.py'][1]),('busybox',busy)]:
        init.add(name,data)
    init.add('TRAILER!!!',mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='factory-net-') as temp:
        (Path(temp)/'init.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+init.raw)
        args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
              '-m','1536','-display','none','-nodefaults','-no-user-config','-nic','none',
              '-monitor','none','-serial','stdio','-no-reboot','-kernel',build.CACHE/'generic.kernel',
              '-initrd','init.cpio','-append','console=ttyAMA0 panic=1 loglevel=4 noresume rdinit=/net-test',
              '-drive','file='+str(media)+',format=raw,if=none,id=src,readonly=on',
              '-device','virtio-blk-device,drive=src','-netdev','hubport,id=lease,hubid=7',
              '-device','virtio-net-device,netdev=lease,mac=52:54:00:01:02:03',
              '-netdev','hubport,id=router,hubid=7',
              '-device','virtio-net-device,netdev=router,mac=52:54:00:01:02:04']
        p=subprocess.run(args,cwd=temp,input=b'',capture_output=True,timeout=120)
        build.check(p.returncode==0 and b'NETWORK-LAB-PASS' in p.stdout,(p.stdout+p.stderr)[-1400:])
        print('Isolated DHCP, route application, repeated lease and disconnect passed. DNS calls simulated.')


if __name__=='__main__':
    run(Path(sys.argv[1]))
