"""Small PID 1 for an offline hardware diagnostic. No system services or disk access."""
import ctypes
import os
import select
import signal
import sys
import time

AUTOBOOT = 0x01234567
NO_NEW_PRIVS = 38


def reboot():
    print("Returning to the boot menu. Let UOS start.", flush=True)
    time.sleep(2)
    libc.reboot(AUTOBOOT)
    raise OSError(ctypes.get_errno(), 'reboot')


def session(tty, notify):
    import fcntl
    import termios
    os.setsid()
    dev = os.open('/dev/' + tty, os.O_RDWR | os.O_NOCTTY)
    fcntl.ioctl(dev, termios.TIOCSCTTY, 0)
    os.tcsetpgrp(dev, os.getpgrp())
    for fd in (0, 1, 2):
        os.dup2(dev, fd)
    os.close(dev)
    os.dup2(notify, 3, inheritable=True)
    if notify != 3:
        os.close(notify)
    os.setgroups([])
    os.setgid(1000)
    os.setuid(1000)
    if os.getuid() != 1000 or libc.prctl(NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise RuntimeError('privilege drop')
    os.chdir('/home/ubuntu')
    print("KIRIN B - Console open. Starting ordinary Ubuntu user.", flush=True)
    env = dict(TERM='linux', HOME='/home/ubuntu', USER='ubuntu', LOGNAME='ubuntu',
               LANG='C.UTF-8', PATH='/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin')
    os.execve('/bin/bash', ['bash', '/usr/local/bin/kirin-console'], env)


def count_keyboard_handlers(lines):
    # In /proc/bus/input/devices "kbd" is often attached to the equals sign.
    return sum('kbd' in line.partition('Handlers=')[2].split()
               for line in lines if line.startswith('H:'))


def wired_candidate(device, simulation=False):
    """Match only the observed Ethernet controller or an isolated QEMU test device."""
    try:
        driver = (device/'driver').resolve(strict=True).name
        if simulation:
            return driver == 'virtio_net'
        return (driver == 'r8152' and (device.parent/'idVendor').read_text().strip() == '0bda'
                and (device.parent/'idProduct').read_text().strip() == '8153')
    except OSError:
        return False


def ethernet(tty, args):
    from pathlib import Path
    import json
    import subprocess
    import re

    simulated = ('kirin_qemu_link' in args and tty == 'ttyAMA0' and
                 b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes())
    for _ in range(12):
        found = [p.name for p in Path('/sys/class/net').iterdir()
                 if re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,14}',p.name)
                 and (not simulated or p.name == 'eth0') and wired_candidate((p/'device').resolve(), simulated)]
        if found:
            break
        time.sleep(0.5)
    if len(found) != 1:
        print('KIRIN LAN - No unique supported adapter. Offline.')
        return
    nic = found[0]
    print('KIRIN LAN - Requesting an IPv4 address.')
    with open('/run/kirin-lan.log', 'xb') as log:
        os.fchmod(log.fileno(),0o600)
        process = subprocess.Popen(['/usr/sbin/dhcpcd','-4','-B','-L','--nodev','-t','15',
                                    '-c','/usr/local/sbin/kirin-dns',nic],
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)

    def ip(*options):
        return json.loads(subprocess.check_output(['/usr/bin/ip','-4','-j',*options],
                                                  timeout=2, stderr=subprocess.DEVNULL))

    for _ in range(40):
        if process.poll() is not None:
            print('KIRIN LAN - Client exited:', process.returncode)
            break
        addresses = ip('addr','show','dev',nic,'scope','global')
        if any(entry.get('addr_info') for entry in addresses) and ip('route','show','default','dev',nic):
            if simulated:
                if not (any(r.get('gateway') == '192.0.2.1' for r in ip('route','show','default','dev',nic))
                        and 'nameserver 192.0.2.1' in Path('/etc/resolv.conf').read_text().splitlines()):
                    time.sleep(0.5)
                    continue
                print('Test gateway and resolver verified')
            print('KIRIN LAN - IPv4 and default route ready. No remote login service.')
            return
        time.sleep(0.5)
    print('KIRIN LAN - Address or route unconfirmed. Continuing locally.')
    if simulated:
        print(Path('/run/kirin-lan.log').read_text(errors='replace')[-900:])


def main(tty):
    print("KIRIN A - Ubuntu Python running. Checking memory and input.", flush=True)
    if tty not in ('tty1', 'ttyAMA0') or 'kirin_terminal' not in open('/proc/cmdline').read().split():
        raise RuntimeError('not a terminal trial')
    mounts = [line.split() for line in open('/proc/mounts')]
    if not any(p[1:3] == ['/', 'tmpfs'] for p in mounts) or any(
            p[0].startswith('/dev/') and p[0] != '/dev/root' for p in mounts):
        raise RuntimeError('unexpected mounted device')
    if len(open('/proc/swaps').readlines()) != 1:
        raise RuntimeError('swap active')
    try:
        with open('/proc/bus/input/devices', errors='replace') as f:
            print('Keyboard handler entries at boot (not a key test):', count_keyboard_handlers(f))
    except OSError:
        print('Input device list unavailable. Use the ENTER test below.')
    args = open('/proc/cmdline').read().split()
    if 'kirin_ethernet' in args:
        try:
            ethernet(tty, args)
        except Exception as exc:
            print('KIRIN LAN - Local session only:', type(exc).__name__)
    reader, writer = os.pipe()
    pid = os.fork()
    if not pid:
        os.close(reader)
        try:
            session(tty, writer)
        except BaseException as exc:
            print("KIRIN STOP: opening terminal:", str(exc), flush=True)
            os._exit(1)
    os.close(writer)
    ready, _, _ = select.select([reader], [], [], 120)
    if not ready or os.read(reader, 1) != b'1':
        raise RuntimeError('user terminal not ready')
    os.close(reader)
    while True:
        child, status = os.waitpid(-1, 0)
        if child == pid:
            print('Session ended:', status, flush=True)
            return


if __name__ == '__main__':
    if sys.platform != 'linux' or os.getpid() != 1 or os.getuid() != 0:
        raise SystemExit('for the RAM trial only')
    libc = ctypes.CDLL(None, use_errno=True)
    signal.signal(signal.SIGINT, lambda *_: reboot())
    try:
        main(sys.argv[1])
    except Exception as exc:
        print('KIRIN STOP:', str(exc), flush=True)
        time.sleep(18)
    reboot()
