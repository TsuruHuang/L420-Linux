"""Independent: compare two boots without opening sensors or changing devices.

Runs as the desktop user. GetDevices may activate fprintd, but does not claim
a reader, list enrolled fingers or perform authentication. No station queries.
"""
import json
import os
from pathlib import Path
import re
import stat
import subprocess


def query(*args):
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                                env={**os.environ, 'LC_ALL': 'C'}, timeout=6, check=True)
        return result.stdout.decode().strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None


def children(path):
    try:
        return list(path.iterdir())
    except OSError:
        return None


def read(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return None


def bound(path):
    try:
        return path.readlink().name
    except FileNotFoundError:
        return 'unbound'
    except OSError:
        return None


def present(path, kind=stat.S_ISCHR):
    try:
        return kind(path.stat().st_mode)
    except FileNotFoundError:
        return False
    except OSError:
        return None


def readers():
    reply = query('/usr/bin/gdbus', 'call', '--system', '--dest', 'net.reactivated.Fprint',
                  '--object-path', '/net/reactivated/Fprint/Manager',
                  '--method', 'net.reactivated.Fprint.Manager.GetDevices')
    if reply == '(@ao [],)':
        return 0
    if reply and reply.startswith('([') and reply.endswith('],)'):
        paths = re.findall(r"'/net/reactivated/Fprint/Device/[^']+'", reply)
        if paths:
            return len(paths)
    return None


def network(sys):
    devices = children(sys / 'bus/pci/devices')
    interfaces = children(sys / 'class/net')
    realtek = None
    if devices is not None:
        realtek = []
        for dev in devices:
            vendor, model = read(dev / 'vendor'), read(dev / 'device')
            if None in (vendor, model):
                realtek = None
                break
            if (vendor, model) == ('0x10ec', '0x8168'):
                realtek.append(bound(dev / 'driver'))
    # Interface state only for wired names. Do not read wireless carrier.
    wired = None if interfaces is None else sorted(
        read(d / 'operstate') or 'unreadable' for d in interfaces
        if re.fullmatch(r'eth[0-9]+|en[a-zA-Z0-9]+', d.name))
    return {'r8168_driver': present(sys / 'bus/pci/drivers/r8168', stat.S_ISDIR),
            'rtl8168_bindings': realtek, 'wired_states': wired}


def usb(sys):
    interfaces = children(sys / 'bus/usb/devices')
    if interfaces is None:
        return None
    allowed = {'usbhid', 'usb-storage', 'uas', 'uvcvideo', 'hub', 'r8152',
               'ax88179_178a', 'asix', 'cdc_ether', 'cdc_ncm', 'snd-usb-audio'}
    result = []
    for interface in interfaces:
        if ':' not in interface.name:
            continue
        driver = bound(interface / 'driver')
        if driver is None:
            return None
        if driver in allowed:
            speed = read(interface.resolve().parent / 'speed')
            result.append((driver, speed or 'unknown'))
    return sorted(result)


def main():
    if (os.getuid() != os.geteuid() or os.getuid() == 0 or
            'kirin_partition' not in Path('/proc/cmdline').read_text().split() or
            read(Path('/etc/kirin/partition-v1')) != 'jammy-independent-1'):
        raise SystemExit('Use the Independent desktop account.')
    sys = Path('/sys')
    controllers = children(sys / 'class/bluetooth')
    protocols = query('/usr/bin/hciattach', '-l')
    runtime = Path('/run/user') / str(os.getuid())
    if runtime.is_dir() and runtime.stat().st_uid == os.getuid():
        os.environ['XDG_RUNTIME_DIR'] = str(runtime)
    sinks = query('/usr/bin/pactl', 'list', 'short', 'sinks')
    report = {
        'network': network(sys),
        'bluetooth': {
            'hwbt_node': present(Path('/dev/hwbt')),
            'controllers': None if controllers is None else sum(
                bool(re.fullmatch('hci[0-9]+', d.name)) for d in controllers),
            'stock_tool_hisi': None if protocols is None else any(
                line.split()[:1] == ['hisi'] for line in protocols.splitlines())
        },
        'fingerprint': {'node': present(Path('/dev/fingerprint')),
                        'ubuntu_readers': readers()},
        'usb_interfaces_mbps': usb(sys),
        'audio': {'card0': present(Path('/dev/snd/controlC0')),
                  'alsa_outputs': None if sinks is None else sum(
                      'module-alsa-' in row for row in sinks.splitlines()),
                  'dummy_output': None if sinks is None else 'module-null-sink' in sinks},
        'internal_display': read(sys / 'class/drm/card0-eDP-1/dpms'),
        'hdmi': read(sys / 'class/drm/card0-HDMI-A-1/status'),
    }
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
