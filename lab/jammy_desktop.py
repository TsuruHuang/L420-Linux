"""Read-only Jammy desktop smoke test in an isolated ARM64 VM. No physical targets."""
import secrets
import string
import subprocess
import time

from lab import build, noble_check as desktop, remote
from lab.build import check
from scripts.jammy_media import desktop_partition
from trial.system_build import replace


def fixture(password):
    # Reuse the verified guest kernel, virtual display and one-use login from the Noble lab.
    payload = desktop.fixture(password)
    src = (build.LAB/'noble_init.sh').read_bytes().replace(b'\r\n', b'\n')
    head = src[:src.index(b'mkdir -p /run/base')]
    setup = src[src.index(b'configure_root() {'):]
    start = head + b"""grep -qw jammy_desktop_lab /proc/cmdline
test "$(ls /dev/vd*)" = /dev/vda
test "$(blockdev --getro /dev/vda)" = 1
test "$(blockdev --getsize64 /dev/vda)" = 8714412032
mkdir -p /run/base /run/rw /run/work /run/lock
mount -t ext4 -o ro,noload /dev/vda /run/base
grep -qx 'VERSION_ID="22.04"' /run/base/usr/lib/os-release
mount -t overlay overlay -o lowerdir=/run/base,upperdir=/run/rw,workdir=/run/work /newroot
echo JAMMY-DESKTOP-LAYERS
cd /newroot
test -x usr/lib/systemd/systemd
test -x usr/sbin/gdm3
rm -f var/lib/oem-config/run etc/systemd/system/default.target
for unit in oem-config.target oem-config.service ubiquity.service rpi-eeprom-update.service mkswap.service swapfile.swap; do
    /bin/busybox ln -sf /dev/null "etc/systemd/system/$unit"
done
/bin/busybox ln -sf /lib/systemd/system/graphical.target etc/systemd/system/default.target
/bin/busybox ln -sf /lib/systemd/system/gdm.service etc/systemd/system/display-manager.service
test -f usr/lib/systemd/system/gdm.service
echo 'LIBGL_ALWAYS_SOFTWARE=1' >>etc/environment
cd /
configure_user=yes
""" + setup
    probe = (build.LAB/'noble_check.sh').read_bytes().replace(b'\r\n', b'\n')
    probe = probe[:probe.index(b'echo NOBLE-USER')] + b"""test "$(dpkg-query -W -f='${Version}' systemd)" = 249.11-0ubuntu3.12
test ! -e /swapfile
test "$(wc -l </proc/swaps)" -eq 1
test "$(systemctl is-enabled mkswap.service)" = masked
test "$(systemctl is-enabled swapfile.swap)" = masked
test "$(blockdev --getro /dev/vda)" = 1
as_user sh -c 'echo jammy >/home/labuser/document'
test "$(cat /home/labuser/document)" = jammy
as_user systemd-run --user --unit=jammy-worker /usr/bin/sleep 180
echo JAMMY-LOGIN
sleep 55
as_user systemctl --user is-active --quiet jammy-worker.service
echo JAMMY-WORKER
trap - EXIT
echo JAMMY-POWERDOWN
systemctl poweroff
"""
    c = build.Cpio()
    c.add('jammy-init', start)
    c.add('noble_check.sh', probe)
    c.add('TRAILER!!!', mode=0)
    return payload + c.raw


def command():
    cmd = desktop.command(False)
    cmd = cmd[:cmd.index('-drive')]
    cmd[-1] = replace(cmd[-1], 'rdinit=/noble_init.sh',
                      'jammy_desktop_lab systemd.unit=graphical.target rdinit=/jammy-init')
    return cmd + ['-drive', 'file=root.ext4,if=none,format=raw,id=base,readonly=on',
                  '-device', 'virtio-blk-pci,drive=base']


def run():
    password = ''.join(secrets.choice(string.ascii_lowercase) for _ in range(14))
    with desktop_partition() as part:
        folder = part.parent
        log = folder/'console.log'
        log.touch()
        (folder/'lab.cpio').write_bytes(fixture(password))
        with subprocess.Popen(command(), cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as vm:
            def send(line):
                vm.stdin.write((line+'\n').encode())
                vm.stdin.flush()

            def wait(marker, seconds=350):
                remote.wait_for(vm, log, marker.encode(), seconds)
                print(marker, flush=True)

            def painted(name):
                path = folder/(name+'.ppm')
                path.unlink(missing_ok=True)
                send('screendump '+path.name)
                time.sleep(2)
                return path.exists() and desktop.graphical(path.read_bytes())

            try:
                wait('JAMMY-DESKTOP-LAYERS', 100)
                wait('NOBLE-HANDOFF', 100)
                wait('NOBLE-SYSTEMD')
                wait('NOBLE-GREETER')
                for _ in range(40):
                    time.sleep(4)
                    if painted('greeter'):
                        time.sleep(9)
                        if painted('greeter'):
                            break
                else:
                    raise RuntimeError('no login screen')
                print('Jammy greeter painted', flush=True)
                send('sendkey ret')
                time.sleep(12)
                for letter in password:
                    send('sendkey '+letter)
                    time.sleep(.35)
                send('sendkey ret')
                wait('JAMMY-LOGIN')
                time.sleep(25)
                check(painted('desktop'), 'desktop pixels')
                wait('JAMMY-WORKER', 160)
                wait('JAMMY-POWERDOWN')
                check(vm.wait(timeout=160) == 0, 'shutdown')
                raw = log.read_bytes()
                check(b'Kernel panic' not in raw and b'LAB-FAILED' not in raw, 'guest failure')
                print('Jammy desktop login, document, worker and poweroff passed.')
            finally:
                if vm.poll() is None:
                    vm.kill()
                    vm.wait()


if __name__ == '__main__':
    run()
