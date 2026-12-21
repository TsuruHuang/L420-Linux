"""Build separate Jammy ARM64 .debs in memory. No installation or reboot commands."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
import tarfile

from trial import wifi_update

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT/'trial'
SYSTEM = 'etc/systemd/system/'
LIB = 'usr/local/lib/kirin/'
SOUND = LIB+'sound-v1/'
EXT = 'kirin-wifi@l420.local'
EXTDIR = 'usr/share/gnome-shell/extensions/'+EXT+'/'
PREFIX = 'kirin-l420-'
VERSIONS = {k: '1.0-1' for k in ('device', 'desktop', 'wifi', 'sound', 'bluetooth', 'usb', 'clock')}
VERSIONS['sound'] = '1.0-2'
VERSIONS['wifi'] = '1.1-1'
# These first-generation modules overlap legacy manual installations. Later standalone
# add-ons can opt into first installation on an old desktop without claiming those files.
LEGACY = frozenset(('device','desktop','wifi','sound','bluetooth','usb','clock'))
NEEDS = {
    'device': 'libc6',
    'desktop': 'gdm3, gnome-shell, xserver-xorg-core, libglib2.0-bin',
    'wifi': 'python3-gi, gir1.2-secret-1, gir1.2-gtk-3.0, gnome-keyring, iproute2',
    'sound': 'pulseaudio, pulseaudio-utils, pulseaudio-module-bluetooth',
    'bluetooth': 'bluez',
    'usb': 'udisks2, gvfs, policykit-1',
    'clock': 'python3, ca-certificates',
}
ENABLE = {
    'sockets': ['kirin-nearby.socket'],
    'multi-user': ['kirin-speakers.path', 'kirin-clock.path', 'kirin-online.path'],
    'timers': ['kirin-bluetooth.timer', 'kirin-clock.timer'],
}
MASK = """wpa_supplicant.service wpa_supplicant@.service wpa_supplicant-wired@.service
wpa_supplicant-nl80211@.service dbus-fi.w1.wpa_supplicant1.service
systemd-networkd.service systemd-networkd.socket systemd-networkd-wait-online.service
networkd-dispatcher.service dbus-org.freedesktop.network1.service NetworkManager-wait-online.service
fwupd.service fwupd-refresh.timer lvm2-monitor.service lvm2-pvscan@.service mdmonitor.service
fstrim.timer swap.target swapfile.swap mkswap.service systemd-hibernate-resume@.service
sleep.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target
ssh.service ssh.socket systemd-timesyncd.service apt-daily.timer apt-daily-upgrade.timer
multipathd.service multipathd.socket snapd.service snapd.socket snapd.seeded.service
snapd.autoimport.service pollinate.service""".split()


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pins():
    return json.loads((ROOT/'evidence/factory-drivers.json').read_bytes())


def read(name):
    return (TRIAL/name).read_bytes().replace(b'\r\n', b'\n')


def verify_device(payload):
    require({k: digest(v) for k,v in payload.items()} == pins(), 'unexpected device content')


def components(device=None):
    # Project components can be updated without collecting any firmware again.
    if device is not None:
        verify_device(device)
    result = {k: {} for k in VERSIONS if k != 'device' or device is not None}
    used = set()
    def add(group, name, data, mode=0o644):
        require(name not in used and valid(name) and data, 'unexpected file '+name)
        result[group][name] = mode, data
        used.add(name)

    for name, data in (device or {}).items():
        add('device', name, data, 0o755 if name in (LIB+'busybox', LIB+'hciattach-hisi',
                                                   SOUND+'hwaudioservice-alt') else 0o644)
        if name.startswith(SOUND+'analog-'):
            add('device', 'usr/share/pulseaudio/alsa-mixer/paths/'+name.split('/')[-1], data)
    for group, units in [('sound', ['speakers.path', 'speakers.service']),
                         ('bluetooth', ['bluetooth.timer', 'bluetooth.service']),
                         ('clock', ['clock.path', 'clock.service', 'clock.timer']),
                         ('wifi', ['online.path', 'online.service'])]:
        for suffix in units:
            name = 'kirin-'+suffix
            data = read('independent/'+name)
            if suffix == 'online.service':
                data = data.replace(b'[Unit]\n', b'[Unit]\nConditionPathExists=/etc/kirin/online.json\n')
            add(group, SYSTEM+name, data)
    for group, name in [('sound','amp.py'), ('clock','clock_sync.py'), ('wifi','online.py')]:
        add(group, LIB+name, read('independent/'+name))
    # Keep Ubuntu's packaged /etc/pulse/default.pa intact on a fresh installation.
    add('sound', LIB+'pulse-base.pa', b'.fail\nload-module module-augment-properties\n'
        b'load-module module-native-protocol-unix\nload-module module-always-sink\n'
        b'load-module module-suspend-on-idle\n')
    add('sound', LIB+'default.pa', read('independent/default.pa').replace(
        b'/etc/pulse/default.pa', b'/usr/local/lib/kirin/pulse-base.pa'))
    add('desktop', 'usr/local/bin/kdual', read('independent/kdual'), 0o755)
    add('desktop', 'etc/X11/xorg.conf.d/20-l420.conf', read('panel_kms.conf'))
    add('desktop', 'etc/systemd/system.conf.d/90-kirin-ram.conf', b'[Manager]\nRebootWatchdogSec=0\n')
    add('desktop', 'etc/systemd/logind.conf.d/90-kirin.conf',
        b'[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleSuspendKey=ignore\n')
    add('desktop', 'usr/share/glib-2.0/schemas/99_kirin.gschema.override',
        b'[org.gnome.desktop.interface]\nenable-animations=false\n[org.gnome.desktop.session]\nidle-delay=0\n')
    add('desktop', 'etc/modules-load.d/fwupd-i2c.conf', b'# No firmware updates during preview.\n')
    add('usb', 'etc/udev/rules.d/99-kirin-storage.rules',
        b'SUBSYSTEM=="block", ENV{UDISKS_IGNORE}="1", ENV{SYSTEMD_READY}="0"\n')
    for name in ['etc/udev/rules.d/99-z-kirin-usb.rules', 'etc/udisks2/mount_options.conf',
                 'etc/polkit-1/localauthority/90-mandatory.d/99-kirin-usb.pkla']:
        add('usb', name, read('independent/'+name.split('/')[-1]))
    for path, data in wifi_update.UNITS.items():
        add('wifi', SYSTEM+path.name, data)
    add('wifi', 'usr/local/bin/wifi', read('partition_wifi.py'), 0o755)
    add('wifi', LIB+'nearby.py', read('nearby.py'))
    add('wifi', 'usr/local/bin/kwifi-panel', read('independent/wifi_panel.py'), 0o755)
    add('wifi', 'etc/NetworkManager/conf.d/99-kirin.conf',
        b'[keyfile]\nunmanaged-devices=*\n[connectivity]\nenabled=false\n')
    add('wifi', 'etc/xdg/autostart/kirin-wifi.desktop',
        b'[Desktop Entry]\nType=Application\nName=Kirin Wi-Fi\nExec=/usr/local/bin/wifi --login\n')
    add('wifi', 'usr/share/applications/kirin-wifi.desktop',
        b'[Desktop Entry]\nType=Application\nName=Kirin Wi-Fi\nIcon=network-wireless\n'
        b'Categories=Settings;Network;\nExec=/usr/local/bin/wifi\n')
    for name in ('extension.js','metadata.json'):
        add('wifi', EXTDIR+name, read('independent/'+EXT+'/'+name))
    add('wifi', 'usr/share/glib-2.0/schemas/99_kirin_wifi.gschema.override',
        ("[org.gnome.shell]\nenabled-extensions=['"+EXT+"']\n").encode())
    hook = read('jammy_lease.py').replace(b'kirin_jammy_ram', b'kirin_jammy_login')
    hook = hook.replace(b"['/','overlay']", b"['/','ext4']")
    require(hook.count(b'AUTO = False')==1,'lease policy')
    hook = hook.replace(b'AUTO = False', b'''CONFIG = Path('/etc/kirin/online.json')
AUTO = CONFIG.is_file() and json.loads(CONFIG.read_bytes()) == {"mode":"dhcp"}''')
    add('wifi', LIB+'lease', hook, 0o755)
    add('wifi', SYSTEM+'multi-user.target.d/lease.conf', b'[Unit]\nWants=kirin-lease.path\n')
    cond = b'[Unit]\nConditionKernelCommandLine=kirin_jammy_login\n'
    add('wifi', SYSTEM+'kirin-lease.path', cond+b'[Path]\nPathExists=/run/initramfs/run/kirin-ssh/address-wanted\n')
    add('wifi', SYSTEM+'kirin-lease.service', cond+
        b'[Service]\nExecStart=/usr/local/lib/kirin/lease\nUMask=0077\nNoNewPrivileges=yes\n'
        b'CapabilityBoundingSet=CAP_NET_RAW CAP_NET_ADMIN CAP_NET_BIND_SERVICE\n'
        b'StandardOutput=null\nStandardError=null\n')
    return result


def valid(name):
    return (re.fullmatch(r'[a-zA-Z0-9_@./+-]+', name) and not name.startswith('/')
            and not any(x in ('','.','..') for x in name.split('/')))


def tar(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w', format=tarfile.GNU_FORMAT) as out:
        require(all(valid(path) for path in files), 'relative regular file required')
        parents = {str(d) for path in files for d in PurePosixPath(path).parents if str(d) != '.'}
        for folder in sorted(parents):
            entry = tarfile.TarInfo('./'+folder+'/')
            entry.type = tarfile.DIRTYPE
            entry.mode = 0o700 if folder.startswith('etc/polkit-1/localauthority') else 0o755
            out.addfile(entry)
        for path, (mode, data) in sorted(files.items()):
            entry = tarfile.TarInfo('./'+path)
            entry.size, entry.mode = len(data), mode
            out.addfile(entry, io.BytesIO(data))
    return stream.getvalue()


def deb(group, files, version):
    require(group in VERSIONS and re.fullmatch(r'\d+\.\d+-\d+', version), 'component or version')
    dependencies = NEEDS[group]
    if group in ('wifi','sound','bluetooth'):
        dependencies += ', kirin-l420-device (>= 1.0-1)'
    control = (f'Package: {PREFIX}{group}\nVersion: {version}\nArchitecture: arm64\n'
               f'Maintainer: L420 local build <build@localhost>\nDepends: {dependencies}\n'
               f'Description: Local Kirin L420D Jammy {group} support\n').encode()
    meta = {'control': (0o644, control)}
    config = ''.join('/'+p+'\n' for p in sorted(files) if p.startswith('etc/'))
    if config:
        meta['conffiles'] = (0o644, config.encode())
    output = bytearray(b'!<arch>\n')
    def compressed(entries):
        # Python 3.12 inherits zlib's host OS byte. Keep the release host-independent.
        data = gzip.compress(tar(entries), compresslevel=9, mtime=0)
        return data[:9] + b'\xff' + data[10:]
    for name, raw in [('debian-binary', b'2.0\n'), ('control.tar.gz', compressed(meta)),
                      ('data.tar.gz', compressed(files))]:
        output.extend(f'{name:<16}{0:<12}{0:<6}{0:<6}{"100644":<8}{len(raw):<10}`\n'.encode())
        output.extend(raw)
        if len(raw)%2:
            output.extend(b'\n')
    return bytes(output)


def release(groups):
    require(groups.keys() == VERSIONS.keys(), 'incomplete hardware release')
    assets, packages, files = {}, {}, {}
    for group, version in VERSIONS.items():
        raw = deb(group, groups[group], version)
        packages[group] = digest(raw)
        files[group+'.deb'] = 0o600, raw
        for name, (mode, content) in groups[group].items():
            require(name not in assets, 'duplicate destination')
            assets[name] = [mode,digest(content)]
    plan = dict(assets=assets, masks=MASK, enable=ENABLE, versions=VERSIONS,
                packages=packages, target='jammy-independent-1', architecture='arm64',
                boot_flags=['kirin_partition','kirin_jammy_login','noresume'])
    return files, plan
