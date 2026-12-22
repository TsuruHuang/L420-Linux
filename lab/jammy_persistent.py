"""Boot an isolated copy of the installed Jammy disk twice, without package media."""
from datetime import datetime, timezone
from scripts import archive_zstd as zstd
import io
from pathlib import Path
import secrets
import shutil
import string
import subprocess
import sys
import tarfile
import tempfile
import time

from lab import build, noble_check as desktop, remote
from lab.build import check
from lab.jammy_apt import script
from scripts.jammy_media import ROOT
from scripts import toolkit


def guest_modules():
    """Match the QEMU kernel only. Never use these modules for a hardware image."""
    version = build.KERNELS['generic']
    prefix = 'lib/modules/'+version+'/'
    out = io.BytesIO()
    with build.deb(desktop.verified_assets()) as source, tarfile.open(fileobj=out, mode='w') as target:
        for entry in source:
            name = entry.name.removeprefix('./')
            if not entry.isfile() or not name.startswith(prefix):
                continue
            check('..' not in name.split('/'), 'module path')
            raw = source.extractfile(entry).read()
            if name.endswith('.ko.zst'):
                name = name[:-4]
                raw = zstd.decompress(raw)
            item = tarfile.TarInfo(name.removeprefix('lib/modules/'))
            item.size = len(raw)
            target.addfile(item, io.BytesIO(raw))
    return out.getvalue()


def shutdown():
    original = script('noble_shutdown.sh')
    marker = b'test "$(findmnt -nro SOURCE -M /host)" = "$outer"'
    check(original.count(marker) == 1, 'shutdown verification changed')
    return original.replace(marker, b"""grep -qw jammy_persistent_lab /proc/cmdline
# v249 leaves the nested backing mount under the previous root. Keep it
# available for offline checks before unmounting that root recursively.
if ! findmnt -M /host >/dev/null; then
    src=/oldroot/run/initramfs/host
    test "$(findmnt -nro SOURCE -M "$src")" = "$outer"
    test "$(findmnt -nro FSTYPE -M "$src")" = ext4
    test "$(cat "$src/notes.txt")" = 'fictional personal data, for testing only'
    mount --make-rprivate /
    mount --move "$src" /host
    echo JAMMY-BACKING-MOVED
fi
""" + marker)


def fixture(password, second=False, profile=None):
    # The build already populated both loop images. Never run the disk creation branches.
    init = script('noble_init.sh')
    common = init[:init.index(b'mkdir -p /run/base')]
    setup = init[init.index(b'test -x /newroot/sbin/init'):]
    # The cloud root uses an absolute symlink, resolved inside the new root only.
    setup = setup.replace(b'test -x /newroot/sbin/init',
                          b'/bin/busybox chroot /newroot /usr/bin/test -x /sbin/init')
    setup = setup.replace(b'test -x usr/sbin/wpa_supplicant', b'test ! -x usr/sbin/wpa_supplicant')
    start = common + b"""grep -qw jammy_persistent_lab /proc/cmdline
test "$(ls /dev/vd*)" = /dev/vda
/bin/busybox date -u -s "$(cat /lab-clock)" >/dev/null
. /open-existing
test ! -e /newroot/swapfile
test -f /newroot/etc/cloud/cloud-init.disabled
if grep -qw first_boot /proc/cmdline; then
    cd /newroot
    test -x usr/sbin/gdm3
    test -f usr/lib/systemd/system/gdm.service
    test ! -e "usr/lib/modules/$(uname -r)"
    mkdir -p usr/lib/modules
    tar -xf /vm-modules.tar -C usr/lib/modules
    test -f "usr/lib/modules/$(uname -r)/modules.builtin"
    /bin/busybox chroot . /sbin/depmod -a "$(uname -r)"
    echo JAMMY-VM-MODULES
    for unit in ssh.service ssh.socket apt-daily.timer apt-daily-upgrade.timer NetworkManager-wait-online.service; do
        /bin/busybox ln -sf /dev/null "etc/systemd/system/$unit"
    done
    # Jammy registers /sbin in dpkg even on systems with a merged /usr.
    /bin/busybox chroot . /usr/bin/dpkg-statoverride --update --add root root 000 /sbin/wpa_supplicant
    test ! -e opt/codex-lab
    mkdir -p opt/codex-lab
    cp /codex.tgz opt/codex-lab/package.tgz
    /bin/busybox chroot . /usr/bin/tar --no-same-owner -xzf /opt/codex-lab/package.tgz -C /opt/codex-lab
    rm opt/codex-lab/package.tgz
    test -x opt/codex-lab/bin/codex
    /bin/busybox ln -sf /lib/systemd/system/graphical.target etc/systemd/system/default.target
    /bin/busybox ln -sf /lib/systemd/system/gdm.service etc/systemd/system/display-manager.service
    echo LIBGL_ALWAYS_SOFTWARE=1 >>etc/environment
    cd /
fi
""" + setup
    storage = script('noble_install.sh')
    # Retain only open, read-only consistency checks and mount operations.
    existing = b''
    while b'if grep -qw first_boot' in storage:
        head, branch = storage.split(b'if grep -qw first_boot', 1)
        existing += head
        storage = branch.split(b'\nfi\n', 1)[1]
    existing += storage
    check(b'mke2fs' not in existing and b'fallocate' not in existing, 'storage must be prebuilt')
    probe = script('noble_check.sh').split(b'echo NOBLE-USER', 1)[0] + script('jammy_session.sh')
    c = build.Cpio()
    if not second:
        c.add('vm-modules.tar', guest_modules())
        raw = (toolkit.CACHE/'codex.tgz').read_bytes()
        check(build.sha256(raw).hexdigest() == toolkit.CODEX_SHA, 'Codex archive')
        c.add('codex.tgz', raw)
    if profile:
        start, probe = profile.configure(c, start, probe, second)
    c.add('jammy-desktop', start)
    c.add('open-existing', existing)
    c.add('shutdown', shutdown())
    c.add('noble_check.sh', probe)
    c.add('lab-clock', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S').encode())
    c.add('TRAILER!!!', mode=0)
    return desktop.fixture(password) + c.raw


def command(second):
    cmd = desktop.command(False, installed=True, readback=True)
    i = cmd.index('-append')+1
    cmd[i] = cmd[i].replace('rdinit=/noble_init.sh', 'jammy_persistent_lab rdinit=/jammy-desktop')
    if not second:
        cmd[i] = cmd[i].replace('readback', 'first_boot')
    return cmd


def boot(folder, password, second, profile=None):
    disk = folder/'target.raw'
    check(folder.resolve().parent == ROOT.resolve() and folder.name.startswith('session-')
          and disk.is_file() and not disk.is_symlink() and disk.stat().st_nlink == 1
          and disk.stat().st_size == 9 * 1024**3, 'invalid lab disk')
    log = folder/'console.log'
    log.touch()
    initrd = folder/'lab.cpio'
    initrd.write_bytes(fixture(password, second, profile))
    cmd = command(second)
    if profile:
        profile.network(cmd)
    with subprocess.Popen(cmd, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as vm:
        def send(line):
            vm.stdin.write((line+'\n').encode())
            vm.stdin.flush()

        def wait(marker, seconds=400):
            remote.wait_for(vm, log, marker.encode(), seconds)
            print(marker, flush=True)

        def painted(name):
            path = folder/(name+'.ppm')
            path.unlink(missing_ok=True)
            send('screendump '+path.name)
            time.sleep(2)
            return path.exists() and desktop.graphical(path.read_bytes())

        try:
            wait('NOBLE-VIRTUAL-SEAT', 90)
            initrd.unlink()
            if second:
                wait('NOBLE-READBACK')
            wait('NOBLE-HANDOFF')
            wait('NOBLE-SYSTEMD')
            wait('NOBLE-GREETER')
            for _ in range(40):
                time.sleep(4)
                if painted('greeter'):
                    time.sleep(10)
                    if painted('greeter'):
                        break
            else:
                raise RuntimeError('no login screen')
            send('sendkey ret')
            time.sleep(12)
            for letter in password:
                send('sendkey '+letter)
                time.sleep(.35)
            send('sendkey ret')
            wait('JAMMY-USER')
            if profile:
                wait('JAMMY-AUTO-LAN' if second else 'JAMMY-SAVED-LAN')
            wait('JAMMY-READBACK' if second else 'JAMMY-APP-INSTALLED')
            wait('JAMMY-CODEX')
            wait('JAMMY-FILES')
            time.sleep(27)
            check(painted('desktop'), 'desktop pixels')
            wait('JAMMY-WORKER')
            wait('JAMMY-POWERDOWN')
            wait('STORAGE-CLEAN')
            check(vm.wait(timeout=120) == 0, 'shutdown')
            raw = log.read_bytes()
            check(b'Kernel panic' not in raw and b'LAB-FAILED' not in raw, 'guest failure')
        finally:
            if vm.poll() is None:
                vm.kill()
                vm.wait()
            initrd.unlink(missing_ok=True)


def run(source, profile=None):
    check(source.resolve().parent == ROOT.resolve() and source.name.startswith('build-')
          and b'JAMMY-BUILD-CLEAN' in (source/'console.log').read_bytes(), 'incomplete build')
    folder = Path(tempfile.mkdtemp(dir=ROOT, prefix='session-'))
    print('Testing', folder.name, flush=True)
    password = ''.join(secrets.choice(string.ascii_lowercase) for _ in range(14))
    shutil.copyfile(source/'target.raw', folder/'target.raw')
    boot(folder, password, False, profile)
    for name in ('console.log', 'greeter.ppm', 'desktop.ppm'):
        (folder/name).rename(folder/('first-'+name))
    boot(folder, password, True, profile)
    print('Jammy persistent desktop passed both logins and clean shutdowns.')


if __name__ == '__main__':
    run(ROOT/sys.argv[1])
