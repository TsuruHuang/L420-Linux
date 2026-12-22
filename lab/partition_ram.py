"""Only verify the RAM maintenance storage guards, offline tools and disk immutability."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from lab import build, jammy_l420, jammy_shape, vm
from lab.build import check
from scripts.jammy_media import digest
from scripts import partition_stage
from trial import jammy_ram_build, partition_ram_build as field
from trial.system_build import replace


class Probe:
    native_exit = True
    pack = staticmethod(field.pack)

    @staticmethod
    def parts(cfg, base):
        entry, files = field.parts(cfg, base)
        helper = partition_stage.configure(field.pack(entry, files))
        login=(partition_stage.ROOT/'partition_sssd.py').read_bytes().replace(b'\r\n',b'\n')
        files['payload/usr/local/sbin/lab-policy'] = (0o600,helper+login+b"""
import os
from pathlib import Path
assert b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
root=Path('/run/lab-policy')
units=root/'etc/systemd/system'
units.mkdir(parents=True)
(units/'dbus-org.freedesktop.network1.service').symlink_to('/lib/systemd/system/systemd-networkd.service')
(root/'usr/lib').mkdir(parents=True)
(root/'usr/lib/os-release').write_text('VERSION_ID="22.04"')
def check(ok, msg):
    if not ok: raise ValueError(msg)
def setup_account(password):
    assert password is None
configure(None)
for unit in ('systemd-networkd.service','systemd-networkd.socket','systemd-networkd-wait-online.service',
             'dbus-org.freedesktop.network1.service','networkd-dispatcher.service'):
    assert os.readlink(units/unit)=='/dev/null'
    assert os.readlink(Path('/etc/systemd/system')/unit)=='/dev/null'
assert not os.path.lexists(units/'kirin-lease.service')
assert not os.path.lexists(units/'NetworkManager.service')
assert 'LP_NUM_THREADS=3' in (root/'etc/environment').read_text().splitlines()
wants=units/'multi-user.target.wants'
wants.mkdir()
sssd=wants/'sssd.service'
sssd.symlink_to('/lib/systemd/system/sssd.service')
cfg=root/'etc/sssd'
(cfg/'conf.d').mkdir(parents=True)
for config in (cfg/'sssd.conf',cfg/'conf.d/realm.conf'):
    config.touch()
    assert not standalone_login(root) and sssd.is_symlink()
    config.unlink()
assert standalone_login(root) and not os.path.lexists(sssd)
assert not standalone_login(root)
print('PARTITION-POLICY-PASS',flush=True)
""")
        src = files[field.KEY][1]
        # Seed predates Daily. Supply a dummy, non-authenticating verifier in the VM only.
        src = replace(src, b'        previous = account()', b"""        check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(), 'lab')
        check(account() is None, 'not a blank fixture')
        previous = b'$6$lab$' + b'a'*86""")
        files[field.KEY] = (0o600, src)
        # Exercise the helper up to sshd configuration validation. No listener.
        ssh = replace(field.SSH.replace(b'sdd', b'vda'), b'sshd -De', b'sshd -t')
        files['payload/usr/local/bin/kmaint'] = (0o755, ssh)
        kssh = (partition_stage.ROOT/'partition_ssh.sh').read_bytes().replace(b'\r\n',b'\n')
        bounds = kssh[kssh.index(b'grep -qw kirin_partition'):kssh.index(b'test "$(findmnt -nro FSTYPE -M /run)')]
        kssh = replace(kssh,bounds,b'grep -q linux,dummy-virt /proc/device-tree/compatible\n')
        kssh = replace(kssh,b'exec /usr/sbin/sshd -De -f "$cfg"',b'exit 1')
        files['payload/usr/local/bin/lab-kssh'] = (0o755,kssh)
        return entry, files

    @staticmethod
    def login_script(src):
        guards = src.split(b'echo KIRIN-GUARDS')[0]
        return replace(guards, b' = L\n', b' = P\n') + b"""
test "$(findmnt -nro FSTYPE -T /home/ubuntu)" = overlay
python3 -ISB /usr/local/sbin/lab-policy
test ! -e /etc/systemd/system/kirin-home.service
test -x /usr/local/bin/kmaint
dash -n /usr/local/bin/kmaint
for name in sudo cmp ssh-keygen install resize2fs e2fsck; do command -v "$name"; done
test -x /usr/sbin/sshd
test -s /run/initramfs/etc/kirin/authorized_keys
test -s /run/initramfs/etc/kirin/ssh-local.conf
if grep -q ' /dev/vda' /proc/self/mountinfo; then exit 1; fi
e2fsck -fn /dev/vda5
test "$(blockdev --getro /dev/vda5)" = 1
dash -n /usr/local/bin/lab-kssh
/usr/local/bin/lab-kssh --check
before="$(ssh-keygen -lf /run/kirin-ssh/host.pub)"
/usr/local/bin/lab-kssh --check
test "$before" = "$(ssh-keygen -lf /run/kirin-ssh/host.pub)"
test ! -e /run/kirin-ssh/sshd.pid
/usr/local/bin/kmaint >/dev/null
test ! -e /run/kirin-ssh/sshd.pid
trap - EXIT
echo MAINTENANCE-PASS
systemctl poweroff
"""


def run():
    src = build.CACHE/'jammy-z9pqwd6u'
    seed = src/'preview.raw'
    vm.fixture(seed, src, extra_data_mib=12288)
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='ram-check-') as temp:
        folder = Path(temp)
        check(folder.resolve().parent == build.CACHE.resolve(), 'workspace')
        disk = folder/'target.raw'
        shutil.copyfile(seed, disk)
        vm.fixture(disk, folder, extra_data_mib=12288)
        sha = (src/'sha256').read_text()
        check(digest(disk) == sha, 'seed changed')
        cmd = jammy_l420.command()
        i = cmd.index('-append')+1
        cmd[i] = replace(cmd[i], jammy_ram_build.FLAGS, field.FLAGS)
        cmd[cmd.index('-monitor')+1] = 'none'
        check(cmd.count('-drive') == 1 and cmd[cmd.index('-drive')+1] ==
              'file=target.raw,if=none,format=raw,id=target' and cmd[cmd.index('-nic')+1] == 'none'
              and '-netdev' not in cmd and '-no-reboot' in cmd, 'isolation')
        base = jammy_ram_build.native.system.home.base()
        cfg = jammy_shape.config(src, 12288)
        (folder/'lab.cpio').write_bytes(jammy_l420.fixture(cfg, base, 'normal', Probe))
        print('RAM storage check starting', flush=True)
        p = subprocess.Popen(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        log = folder/'console.log'
        try:
            for _ in range(350):
                try:
                    p.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    data = log.read_bytes() if log.exists() else b''
                    if any(word in data for word in (b'LAB-FAILED', b'KIRIN STOP', b'Kernel panic')):
                        break
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        data = log.read_bytes()
        check(p.returncode == 0 and b'MAINTENANCE-PASS' in data and b'PARTITION-POLICY-PASS' in data
              and b'reboot: Power down' in data
              and b'Kernel panic' not in data, data[-1800:])
        check(digest(disk) == sha, 'disk changed')
        print('PASS maintenance guards, offline check, poweroff, synthetic disk unchanged')


if __name__ == '__main__':
    run()
