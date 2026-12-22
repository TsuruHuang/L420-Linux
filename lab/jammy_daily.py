"""Password sign-in and two native exits on one disposable synthetic machine."""
import argparse
import hashlib
import os
import secrets
import shutil
import string
import subprocess
import tempfile
import time

from lab import build, jammy_disk, jammy_l420, jammy_shape, noble_check, vm
from lab.build import check
from scripts.jammy_media import digest
from trial import jammy_daily_build as field
from trial.system_build import replace


class Guest(jammy_disk.Guest):
    native_exit = True
    pack = staticmethod(field.pack)

    def parts(self, cfg, base):
        entry, files = field.parts(cfg, base)
        boot = files[field.KEY][1]
        if self.password:
            files['one-use'] = (0o600, self.password.encode())
            boot = replace(boot, b'def create_password():', b"""def create_password():
    check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(), 'lab')
    data = Path('/one-use').read_bytes()
    Path('/one-use').unlink()
    return data

def unused():""")
        files[field.KEY] = (0o600, boot)
        return entry, files

    @staticmethod
    def login_script(src):
        body = jammy_disk.Guest.login_script(src)
        body = replace(body, b' = ext4', b' = overlay')
        body = replace(body, body[body.index(b'test -f /etc/kirin/jammy-installed'):body.index(b'test "$(stat')],
                       b"""test ! -e /run/initramfs/one-use
test ! -e /run/initramfs/preview-source/root
test "$(findmnt -nro SOURCE -M /home/ubuntu)" = '/dev/vda5[/root/.kirin-jammy-home-v1/ubuntu]'
test "$(findmnt -nro OPTIONS -M /home/ubuntu | grep -c 'nosuid,nodev')" = 1
test "$(stat -c %u /home/ubuntu)" = 1000
systemctl is-active kirin-home.service
""")
        return replace(body, b'echo JAMMY-EXIT\nsystemctl poweroff', b"""as_user sh -ec '
    cd "$HOME"
    codex --version | grep -F 0.178.0
    codex exec --help | grep -q "codex exec"
    test "$(timeout 60 codex sandbox -- python3 -c "print(6*7)")" = 42
'
echo JAMMY-CODEX
echo JAMMY-EXIT
if grep -qw first_boot /proc/cmdline; then systemctl reboot; else systemctl poweroff; fi""")


def protected(disk, cfg):
    start, size = cfg['parts'][4]
    with disk.open('rb') as f:
        h = hashlib.sha256(f.read(start*512))
        f.seek((start+size)*512)
        h.update(f.read())
        return h.digest()


def cycle(folder, cfg, base, password, first):
    action = 'reboot' if first else 'poweroff'
    cmd = jammy_l420.command()
    i = cmd.index('-append')+1
    cmd[i] = replace(cmd[i], field.old.retry.FLAGS, field.FLAGS) + (' first_boot' if first else ' readback')
    check('-no-reboot' in cmd and cmd[cmd.index('-nic')+1]=='none' and '-netdev' not in cmd
          and cmd.count('-drive')==1 and cmd[cmd.index('-drive')+1]=='file=target.raw,if=none,format=raw,id=target',
          'isolation')
    cmd += ['-netdev','user,id=lease,restrict=on,ipv6=off','-device','virtio-net-device,netdev=lease']
    initrd = folder/'lab.cpio'
    initrd.write_bytes(jammy_l420.fixture(cfg,base,'normal',Guest(password if first else '')))
    log = folder/'console.log'
    log.touch(exist_ok=False)
    try:
        with subprocess.Popen(cmd,cwd=folder,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL) as proc:
            def send(s):
                proc.stdin.write((s+'\n').encode())
                proc.stdin.flush()

            def wait(marker, limit=420):
                for _ in range(limit*2):
                    data = log.read_bytes()
                    if marker.encode() in data:
                        print(marker,flush=True)
                        return
                    if proc.poll() is not None or any(x in data for x in (b'LAB-FAILED',b'Kernel panic',b'KIRIN STOP')):
                        break
                    time.sleep(.5)
                raise RuntimeError('no '+marker)

            try:
                wait('Personal files on disk')
                wait('KIRIN-GUARDS')
                wait('JAMMY-GREETER')
                for _ in range(35):
                    path = folder/'screen.ppm'
                    path.unlink(missing_ok=True)
                    send('screendump screen.ppm')
                    time.sleep(5)
                    if path.exists() and noble_check.graphical(path.read_bytes()):
                        break
                else:
                    raise RuntimeError('no greeter pixels')
                time.sleep(15)
                send('sendkey ret')
                time.sleep(12)
                for letter in password:
                    send('sendkey '+letter)
                    time.sleep(.35)
                send('sendkey ret')
                wait('JAMMY-SAVED-LAN' if first else 'JAMMY-AUTO-LAN')
                if not first:
                    wait('JAMMY-DOCUMENT')
                wait('JAMMY-CODEX')
                wait('JAMMY-EXIT')
                wait('Home safely closed.')
                wait('Late shutdown reached: '+action)
                wait('reboot: Restarting system' if first else 'reboot: Power down')
                check(proc.wait(timeout=45)==0 and b'Kernel panic' not in log.read_bytes(),'shutdown')
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    finally:
        initrd.unlink(missing_ok=True)
        log.rename(folder/(action+'.log'))


def discard_passed_copy(folder, created):
    """Remove just the VM disk created by this run. Keep logs and screenshots."""
    disk = folder/'target.raw'
    check(folder.name.startswith('daily-') and
          folder.parent == build.CACHE/'jammy-z9pqwd6u' and
          disk.resolve(strict=True) == disk and disk.is_relative_to(build.CACHE),
          'unexpected scratch location')
    vm.fixture(disk,folder,extra_data_mib=12288)
    check(created.st_ino and os.path.samestat(created,disk.lstat()),'scratch disk replaced')
    disk.unlink()


def run(*, keep_disk=False):
    source = build.CACHE/'jammy-z9pqwd6u'
    seed = source/'preview.raw'
    vm.fixture(seed,source,extra_data_mib=12288)
    cfg = jammy_shape.config(source,12288)
    folder = build.Path(tempfile.mkdtemp(dir=source,prefix='daily-'))
    print(folder.name,flush=True)
    disk = folder/'target.raw'
    with disk.open('xb') as target, seed.open('rb') as original:
        created = os.fstat(target.fileno())
        shutil.copyfileobj(original,target,length=4*1024**2)
    vm.fixture(disk,folder,extra_data_mib=12288)
    check(digest(disk)==(source/'sha256').read_text(),'source changed')
    before = protected(disk,cfg)
    base = field.old.ram.native.system.home.base()
    proof = field.signature(cfg,base)
    password = ''.join(secrets.choice(string.ascii_lowercase) for _ in range(14))
    for first in (True,False):
        cycle(folder,cfg,base,password,first)
        check(before==protected(disk,cfg),'write outside synthetic Data')
    check(proof==field.signature(cfg,base),'drift')
    if not keep_disk:
        discard_passed_copy(folder,created)
    print('PASS',proof,flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--keep-disk', action='store_true', help='keep the synthetic disk even on success')
    run(keep_disk=parser.parse_args().keep_disk)


if __name__=='__main__':
    main()
