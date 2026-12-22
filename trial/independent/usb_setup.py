"""Independent only. Stage the reviewed policies before starting the disk service."""
import os
from pathlib import Path
import subprocess
import time

BASE = Path('/etc/udev/rules.d/99-kirin-storage.rules')
MASK = Path('/etc/systemd/system/udisks2.service')
FILES = (
    Path('/etc/polkit-1/localauthority/90-mandatory.d/99-kirin-usb.pkla'),
    Path('/etc/udisks2/mount_options.conf'),
    Path('/etc/udev/rules.d/99-z-kirin-usb.rules'),
)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def output(*args):
    return subprocess.check_output(args, text=True, timeout=12, stdin=subprocess.DEVNULL).strip()


def guard():
    require(os.getuid() == 0 and 'kirin_partition' in Path('/proc/cmdline').read_text().split()
            and Path('/etc/kirin/partition-v1').read_text().strip() == 'jammy-independent-1'
            and output('findmnt', '-nro', 'SOURCE,FSTYPE', '-M', '/') == '/dev/sdd8 ext4'
            and output('id', '-u', 'ubuntu') == '1000', 'wrong system')
    require(BASE.read_text() == 'SUBSYSTEM=="block", ENV{UDISKS_IGNORE}="1", ENV{SYSTEMD_READY}="0"\n',
            'storage guard changed')
    for n in range(1, 8):
        require(Path(f'/sys/class/block/sdd{n}/ro').read_text().strip() == '1', 'partition writable')
    require(output('systemctl', 'show', '-p', 'LoadState', '--value', 'udisks2') == 'masked'
            and os.readlink(MASK) == '/dev/null'
            and output('systemctl', 'show', '-p', 'ActiveState', '--value', 'udisks2') == 'inactive',
            'service already changed')


def permissions():
    pid = output('pgrep', '-u', '1000', '-x', 'gnome-shell')
    require(pid.isdecimal(), 'one active desktop required')
    for action in ('filesystem-mount-system', 'modify-device', 'modify-device-system',
                   'open-device-system', 'manage-swapspace', 'power-off-drive-system',
                   'filesystem-mount', 'eject-media', 'power-off-drive'):
        expected = 0 if action in ('filesystem-mount', 'eject-media', 'power-off-drive') else 1
        result = subprocess.run(['runuser', '-u', 'ubuntu', '--', 'pkcheck', '--process', pid,
                                 '--action-id', 'org.freedesktop.udisks2.' + action],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        require(result.returncode == expected, f'policy {action}: {result.returncode}')


def install(files):
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C')
    os.chdir('/')
    guard()
    require(set(files) == {p.name for p in FILES} and not any(os.path.lexists(p) for p in FILES),
            'unexpected payload or pre-existing files')
    added = []
    try:
        for p in FILES:
            with p.open('x', encoding='ascii') as f:
                added.append(p)
                f.write(files[p.name])
            p.chmod(0o644)
            require(p.read_text() == files[p.name], 'readback')
        time.sleep(2)
        permissions()
        output('udevadm', 'control', '--reload-rules')
        guard()
    except Exception:
        for p in reversed(added):
            if p.read_text() == files[p.name]:
                p.unlink()
        output('udevadm', 'control', '--reload-rules')
        raise
    try:
        output('systemctl', 'unmask', 'udisks2.service')
        output('systemctl', 'start', 'udisks2.service')
        require(output('systemctl', 'is-active', 'udisks2') == 'active', 'disk service')
        permissions()
    except Exception:
        output('systemctl', 'mask', '--now', 'udisks2.service')
        raise
    print('USB policies installed, read back and verified')
