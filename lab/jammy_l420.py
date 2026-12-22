"""Exercise the RAM preview on a fresh copy of a synthetic L420 disk. Never use physical paths."""
import gzip
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from lab import build, jammy_shape as shape, noble_check, vm
from lab.build import check
from scripts.boot_archive import members
from scripts.jammy_media import digest
from trial import jammy_ram_build as preview
from trial.system_build import replace

FAKE = b"""def radio():
    import os,socket,signal,struct
    assert sorted(os.listdir('/sys/class/net')) == ['lo']
    assert not os.path.exists('/preview-source/root')
    s=socket.socket(socket.AF_UNIX)
    s.bind('/run/kirin-radio')
    os.chown('/run/kirin-radio',0,1000)
    os.chmod('/run/kirin-radio',0o660)
    s.listen(1)
    client,_=s.accept()
    _,uid,_=struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    assert uid==1000 and not os.path.ismount('/preview-ram')
    assert not os.path.exists('/preview-ram/image') and not os.path.ismount('/preview-source')
    assert not any(line.startswith(('/dev/vda','overlay ')) for line in open('/proc/mounts'))
    if client.makefile('rb').readline(150)==b'6c6162 '+b'a'*64+b'\\n':
        open('/dev/mock-reconnected','xb').close()
        client.sendall(b'Wi-Fi connected.\\n')
    client.close()
    signal.pause()
"""
CASES = {'normal':None, 'digest':'media digest', 'geometry':'partition geometry',
         'swap':'swap identity', 'anchor':'anchor'}


def fixture(cfg, base, case, preview=preview, checks=b''):
    cfg = dict(cfg)
    if case == 'digest':
        cfg['sha256'] = '0'*64
    if case == 'geometry':
        cfg['parts'] = [[0,1]]+cfg['parts'][1:]
    if case == 'swap':
        cfg['swap'] = cfg['data']
    if case == 'anchor':
        cfg['anchor'] += 1
    entry, files = preview.parts(cfg,base)
    modules = members(noble_check.fixture(''))[1]
    init = build.Cpio()
    inject = b'grep -q linux,dummy-virt /proc/device-tree/compatible\ntest "$(/bin/busybox ls /sys/class/net)" = lo\n'
    inject += b'/bin/busybox date -u -s "'+time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime()).encode()+b'" >/dev/null\n'
    for name in ('autofs4.ko','overlay.ko','virtio_dma_buf.ko','virtio-gpu.ko','virtio_input.ko','binfmt_misc.ko'):
        init.add(name,modules[name][1])
        inject += b'/bin/busybox insmod /'+name.encode()+b'\n'
    init.add('TRAILER!!!',mode=0)
    entry = replace(entry,b'    trap - EXIT',inject+b'    trap - EXIT')
    if getattr(preview, 'local_dhcp', False):
        entry = replace(entry, b'test "$(/bin/busybox ls /sys/class/net)" = lo',
                        b"""test "$(/bin/busybox ls /sys/class/net)" = "$(printf 'eth0\\nlo')"
test "$(/bin/busybox basename "$(/bin/busybox readlink /sys/class/net/eth0/device/driver)")" = virtio_net
/bin/busybox ip link set eth0 name wlan0
/bin/busybox ip link set wlan0 up
echo 10.0.2.2 > /newroot/etc/kirin/controller""")
    if hasattr(preview, 'radio_fixture'):
        files['radio.py'] = (0o600, preview.radio_fixture(files['radio.py'][1]))
    else:
        files['radio.py'] = (0o600,FAKE)
    script = (build.LAB/'jammy_l420.sh').read_bytes().replace(b'\r\n',b'\n')
    if getattr(preview, 'local_dhcp', False):
        script = replace(script, b'test "$(ls /sys/class/net)" = lo',
                         b"""test "$(ls /sys/class/net)" = "$(printf 'lo\\nwlan0')"
test "$(basename "$(readlink /sys/class/net/wlan0/device/driver)")" = virtio_net""", 2)
        script = replace(script, b'echo KIRIN-RADIO-SIM', b"""ip -4 -o addr show dev wlan0 | grep -q 'inet 10\\.0\\.2\\.15/24 '
echo KIRIN-DHCP-LEASE
echo KIRIN-RADIO-SIM""")
    if getattr(preview, 'native_exit', False):
        script = replace(script,b'test -x /run/initramfs/shutdown',
                         b'test ! -e /run/initramfs/shutdown\ntest -f /run/initramfs/radio.py')
    if getattr(preview, 'vendor_none', False):
        script = replace(script, b'if pgrep -x wpa_supplicant; then exit 1; fi',
                         b"""test "$(pgrep -xc wpa_supplicant)" = 1
grep -azqx -- '-Dnone' "/proc/$(pgrep -x wpa_supplicant)/cmdline"
test "$(sha256sum /proc/$(pgrep -x wpa_supplicant)/exe | cut -d' ' -f1)" = "$(
    sha256sum /run/initramfs/opt/kirin-wifi/wpa_supplicant | cut -d' ' -f1)" """.rstrip())
    if getattr(preview, 'test_restart', False):
        script = replace(script, b'systemctl poweroff', b'systemctl reboot')
    if getattr(preview, 'reject_lease', False):
        script = replace(script,b'echo KIRIN-GNOME\n',b"""echo KIRIN-GNOME
echo 10.99.0.2 > /run/initramfs/etc/kirin/controller
as_user python3 -IB - <<'PY'
import runpy
app = runpy.run_path('/usr/local/bin/wifi')
observed = []
app['GLib'].idle_add = lambda callback, text: observed.append(text)
app['submit']('6c6162 '+'a'*64, False)
assert observed == ['W6: Lease outside the local network or invalid.'], observed
PY
for n in $(seq 1 30); do
    if ! systemctl is-active --quiet kirin-lease.service; then break; fi
    sleep 1
done
test ! -e /run/initramfs/run/kirin-ssh/address-result
test ! -e /run/initramfs/run/kirin-ssh/address-wanted
test -z "$(ip -4 -o addr show dev wlan0)"
test -z "$(ip route show default)"
rm /dev/mock-reconnected
echo 10.0.2.2 > /run/initramfs/etc/kirin/controller
echo KIRIN-REJECT-LEASE
""")
    if checks:
        script = replace(script,b'echo KIRIN-UI',checks+b'\necho KIRIN-UI')
    if hasattr(preview,'login_script'):
        script = preview.login_script(script)
    files['payload/usr/local/sbin/lab-check'] = (0o755,script)
    files['payload/etc/systemd/system/graphical.target.d/lab.conf'] = (0o644,b'[Unit]\nWants=lab-check.service\n')
    files['payload/etc/systemd/system/lab-check.service'] = (0o644,b"""[Unit]
After=systemd-logind.service
[Service]
ExecStart=/usr/local/sbin/lab-check
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyAMA0
""")
    return base+preview.pack(entry,files)+gzip.compress(init.raw,mtime=0)


def command(case='normal'):
    cmd = noble_check.command(False,True,True)
    video = cmd.index('virtio-gpu-pci,xres=1280,yres=800')
    cmd[video] = 'virtio-gpu-pci,xres=2160,yres=1440'
    cmd[cmd.index('-m')+1] = '7168'
    cmd[cmd.index('-append')+1] = ('console=ttyAMA0 loglevel=4 systemd.mask=serial-getty@ttyAMA0.service '
                                   'jammy_l420_lab '+preview.FLAGS)
    if case != 'normal':
        cmd[cmd.index('-monitor')+1] = 'none'
        cmd[cmd.index('-serial')+1] = 'chardev:lab'
        cmd += ['-chardev','stdio,id=lab,logfile=console.log,signal=off']
    return cmd


def run(name, case, variant=preview, checks=b''):
    check(variant.FLAGS == preview.FLAGS, 'boot flags differ')
    check(re.fullmatch(r'jammy-[a-z0-9_]+',name) and case in CASES,'fixture name or case')
    folder=build.CACHE/name
    check(folder.resolve().parent == build.CACHE.resolve() and not folder.is_symlink(),'fixture directory')
    seed = folder/'preview.raw'
    vm.fixture(seed,folder,extra_data_mib=shape.EXTRA)
    cfg = shape.config(folder)
    before = (folder/'sha256').read_text()
    trial=Path(tempfile.mkdtemp(dir=folder,prefix=case+'-'))
    print(trial.name,flush=True)
    disk=trial/'target.raw'
    shutil.copyfile(seed,disk)
    vm.fixture(disk,trial,extra_data_mib=shape.EXTRA)
    check(digest(disk)==before,'source changed')
    base = preview.native.system.home.base()
    proof = variant.signature(cfg,base)
    initrd=trial/'lab.cpio'
    initrd.write_bytes(fixture(cfg,base,case,variant,checks))
    log=trial/'console.log'
    log.touch()
    cmd = command(case)
    if getattr(variant, 'local_dhcp', False):
        check(cmd[cmd.index('-nic')+1]=='none' and '-netdev' not in cmd, 'unexpected NIC')
        cmd += ['-netdev','user,id=lease,restrict=on,ipv6=off','-device','virtio-net-device,netdev=lease']
    with subprocess.Popen(cmd,cwd=trial,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL) as proc:
        def send(s):
            proc.stdin.write((s+'\n').encode())
            proc.stdin.flush()

        def wait(marker,limit=240):
            for _ in range(limit*2):
                data=log.read_bytes()
                if marker.encode() in data:
                    print(marker,flush=True)
                    return
                if (proc.poll() is not None or b'LAB-FAILED' in data or b'Kernel panic' in data or
                    b'KIRIN STOP' in data and case=='normal'):
                    break
                time.sleep(.5)
            raise RuntimeError(data[-850:].decode(errors='replace'))

        try:
            if case=='normal':
                wait('Data unmounted. RAM ONLY.')
                wait('Starting Ubuntu 22.04 desktop in RAM.')
                wait('KIRIN-GUARDS')
                wait('KIRIN-GNOME',500)
                if getattr(variant,'reject_lease',False):
                    wait('KIRIN-REJECT-LEASE')
                if getattr(variant,'local_dhcp',False):
                    wait('KIRIN-DHCP-LEASE')
                wait('KIRIN-RADIO-SIM')
                wait('KIRIN-UI')
                send('screendump desktop.ppm')
                time.sleep(3)
                frame = (trial/'desktop.ppm').read_bytes()
                check(noble_check.graphical(frame) and frame.split(b'\n',2)[1]==b'2160 1440','panel resolution')
                wait('KIRIN-POWERDOWN')
                if getattr(variant,'late_marker',False):
                    wait('KIRIN - Late shutdown reached: '+('reboot' if getattr(variant,'test_restart',False)
                                                           else 'poweroff'))
                if getattr(variant, 'native_exit', False):
                    wait('reboot: Restarting system' if variant is not None and
                         getattr(variant,'test_restart',False) else 'reboot: Power down')
                    check(b'KIRIN RAM ONLY' not in log.read_bytes(), 'unexpected shutdown hook')
                else:
                    wait('KIRIN - RAM desktop closed.')
                if getattr(variant, 'test_restart', False) and not getattr(variant,'native_exit',False):
                    wait('KIRIN RAM ONLY. Confirm before ENTER')
                    check(b'Console reset unavailable' not in log.read_bytes(), 'VT reset failed')
                    time.sleep(2)
                    check(proc.poll() is None, 'restarted without confirmation')
                    send('sendkey ret')
                check(b'\n0 loaded units listed.' in log.read_bytes(), 'failed services')
            else:
                wait('KIRIN RAM ONLY. Confirm before ENTER')
                data = log.read_bytes()
                check(('KIRIN STOP ValueError '+CASES[case]).encode() in data and
                      b'Starting Ubuntu 22.04 desktop' not in data,'wrong rejection')
                send('')
            check(proc.wait(timeout=75)==0 and b'Kernel panic' not in log.read_bytes(),'exit')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            initrd.unlink(missing_ok=True)
            check(digest(disk)==before,'disk bytes changed')
            print('Whole disk unchanged',flush=True)
            disk.unlink()
    check(variant.signature(cfg,base)==proof,'source changed during run')
    print('PASS',case,proof,flush=True)


if __name__=='__main__':
    for case in sys.argv[2:]:
        run(sys.argv[1],case)
