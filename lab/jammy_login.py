"""Two password logins on a synthetic Jammy disk. Restricted DHCP, no LAN or forwarding."""
import json
from pathlib import Path
import sys

from lab import build, jammy_persistent, jammy_shape, jammy_lease
from lab.build import check
from lab.jammy_apt import script
from scripts import vendor_radio
from trial import jammy_retry_build as retry, jammy_ram_build, jammy_login
from trial.system_build import replace
from trial.workstation_build import tar_bytes

NIC = br"""test "$(ls /sys/class/net)" = "$(printf 'lo\nwlan0')"
test "$(basename "$(readlink /sys/class/net/wlan0/device/driver)")" = virtio_net"""
VENDOR = b"""test "$(pgrep -xc wpa_supplicant)" = 1
grep -azqx -- '-Dnone' "/proc/$(pgrep -x wpa_supplicant)/cmdline"
test "$(sha256sum /proc/$(pgrep -x wpa_supplicant)/exe | cut -d' ' -f1)" = "$(
    sha256sum /run/initramfs/opt/kirin-wifi/wpa_supplicant | cut -d' ' -f1)" """


def network(cmd):
    check(cmd in (jammy_persistent.command(False),jammy_persistent.command(True)) and
          cmd.count('-nic')==1 and cmd[cmd.index('-nic')+1]=='none' and '-netdev' not in cmd and
          cmd.count('-drive')==1 and cmd[cmd.index('-drive')+1]=='file=target.raw,if=none,format=raw,id=target',
          'unexpected simulation devices')
    cmd[cmd.index('-append')+1] += ' kirin_jammy_login ipv6.disable=1 net.ifnames=0'
    cmd += ['-netdev','user,id=lease,restrict=on,ipv6=off','-device','virtio-net-device,netdev=lease']


def inputs():
    cfg=jammy_shape.config(build.CACHE/'jammy-e1z6_dh6')
    base=jammy_ram_build.native.system.home.base()
    record=json.loads((build.LAB.parent/'evidence/jammy-retry.json').read_text())
    check(retry.signature(cfg,base)==record['signature'],'RAM baseline changed')
    return retry.parts(cfg,base)[1]


def radio(data):
    # The actual vendor client talks to lo via the no-driver API. The radio
    # response is synthetic. Only QEMU DHCP uses the restricted virtual NIC.
    src=jammy_lease.Guest.radio_fixture(data)
    setup=b"""    assert b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
    assert 'jammy_persistent_lab' in Path('/proc/cmdline').read_text().split()
    assert Path('/sys/class/net/wlan0/device/driver').resolve().name=='virtio_net'
    assert os.getuid()==0 and not WANT.exists() and not RESULT.exists()
    HERE.mkdir(mode=0o700)
    prepare()
    assert not probe(20)
"""
    src=replace(src,src[src.index(b'    assert not os.path.exists'):src.index(b'    with socket.socket(socket.AF_UNIX) as server:')],setup)
    for path in (b'/etc/kirin/controller',b'/opt/kirin-wifi',b'/run/kirin-ssh'):
        src=replace(src,path,b'/run/initramfs'+path)
    src += b'\nradio()\n'
    compile(src,'simulation-radio','exec')
    return src


def assets(files):
    root = {'radio.py':(0o600,radio(files['radio.py'][1])),
            'etc/kirin/controller':(0o600,b'10.0.2.2\n')}
    for key,digest in vendor_radio.HISI.items():
        name=Path(key).name
        data=(vendor_radio.CACHE/'hisi'/name).read_bytes()
        check(build.sha256(data).hexdigest()==digest,'unverified vendor file')
        root['opt/kirin-wifi/'+name]=(0o755 if name=='wpa_supplicant' else 0o644,data)
    app=jammy_login.form(files['payload/usr/local/bin/wifi'][1])
    system='etc/systemd/system/'
    lib='usr/local/lib/kirin/'
    guest={'usr/local/bin/wifi':(0o755,app),
           'etc/xdg/autostart/kirin-wifi.desktop':(0o644,b"""[Desktop Entry]
Type=Application
Name=Kirin Wi-Fi
Exec=/usr/local/bin/wifi --login
"""),
           'etc/NetworkManager/conf.d/99-kirin.conf':(0o644,b"""[keyfile]
unmanaged-devices=*
[connectivity]
enabled=false
"""),
           system+'multi-user.target.d/radio.conf':(0o644,b'[Unit]\nWants=lab-radio.service\n'),
           system+'lab-radio.service':(0o644,b"""[Unit]
ConditionKernelCommandLine=jammy_persistent_lab
Before=display-manager.service
[Service]
ExecStart=/usr/bin/python3 -ISB /run/initramfs/radio.py
UMask=0077
StandardError=tty
TTYPath=/dev/ttyAMA0
""")}
    for name in ('etc/pulse/default.pa',system+'multi-user.target.d/lease.conf',system+'kirin-lease.path',
                 system+'kirin-lease.service',lib+'lease'):
        mode,data=files['payload/'+name]
        if name==lib+'lease':
            data=replace(data,b"['/','overlay']",b"['/','ext4']")
        guest[name]=(mode,data.replace(b'kirin_jammy_ram',b'jammy_persistent_lab'))
    return root,guest


def configure(c,start,probe,second):
    root,guest=assets(inputs())
    c.add('lab-radio.tar',tar_bytes(root))
    if not second:
        c.add('lab-guest.tar',tar_bytes(guest))
    start=replace(start,b'test "$(ls /sys/class/net)" = lo',br"""grep -qw kirin_jammy_login /proc/cmdline
test "$(ls /sys/class/net)" = "$(printf 'eth0\nlo')"
test "$(basename "$(readlink /sys/class/net/eth0/device/driver)")" = virtio_net
/bin/busybox ip link set eth0 name wlan0
/bin/busybox ip link set wlan0 up""")
    start=replace(start,b'. /open-existing\n',b""". /open-existing
tar -xf /lab-radio.tar -C /run/initramfs
if grep -qw first_boot /proc/cmdline; then
    tar -xf /lab-guest.tar -C /newroot
    cp /bin/busybox /newroot/usr/local/lib/kirin/busybox
    for unit in systemd-networkd.service systemd-networkd.socket systemd-networkd-wait-online.service networkd-dispatcher.service dbus-org.freedesktop.network1.service; do
        /bin/busybox ln -sf /dev/null "/newroot/etc/systemd/system/$unit"
    done
    echo '[daemon]' > /newroot/etc/gdm3/custom.conf
    echo 'WaylandEnable=false' >> /newroot/etc/gdm3/custom.conf
fi
""")
    probe=replace(probe,b'test "$(ls /sys/class/net)" = lo',NIC,2)
    probe=replace(probe,b'if pgrep -x wpa_supplicant; then exit 1; fi',VENDOR.rstrip(),2)
    probe=replace(probe,b'echo JAMMY-USER\n',b'echo JAMMY-USER\n'+script('jammy_login.sh'))
    return start,probe


if __name__ == '__main__':
    jammy_persistent.run(jammy_persistent.ROOT/'build-recheck-epyf7jbs',sys.modules[__name__])
