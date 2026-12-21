"""Key-only, user-level SSH while the local GNOME terminal requests it."""
import os
from pathlib import Path
import runpy
import select
import signal
import socket
import struct
import subprocess as sp
import sys
import time

SOCK = Path('/run/gnome-debug')
STATE = Path('/run/gnome-sshd')
ACTIVE = Path('/run/gnome-debug-active')
CONF = '/panel/gnome-sshd.conf'


def address():
    if Path('/run/desktop-lan').is_file():
        return runpy.run_path('/panel/network.py')['address']('wlan0')


def terminal(peer):
    pid, uid, _ = struct.unpack('3i', peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    return uid == 1000 and os.readlink('/proc/%d/fd/0' % pid).startswith('/dev/pts/')


def listen(peer, addr):
    key = STATE/'host'
    if not key.exists():
        sp.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'gnome', '-f', key],
               check=True, timeout=20)
    fingerprint = sp.check_output(['ssh-keygen', '-lf', str(key)+'.pub'], timeout=6).split()[1]
    args = ['/usr/sbin/sshd', '-f', CONF, '-o', 'ListenAddress='+addr]
    sp.run(args+['-t'], check=True, timeout=8)
    controller = Path('/etc/kirin/controller').read_text().strip()
    children = {}
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((addr, 2222))
        listener.listen(4)
        ACTIVE.touch()
        peer.sendall(b'SSH '+addr.encode()+b' 2222 '+fingerprint+b'\n')
        while True:
            ready = select.select([peer, listener], [], [], 2)[0]
            if peer in ready or address() != addr:
                break
            for proc in list(children):
                if proc.poll() is not None:
                    children.pop(proc).close()
            if listener in ready:
                conn, remote = listener.accept()
                if remote[0] != controller or len(children) >= 6:
                    conn.close()
                    continue
                child = sp.Popen(args+['-i','-e'], stdin=conn, stdout=conn, stderr=sp.DEVNULL,
                                 start_new_session=True)
                children[child] = conn
    finally:
        listener.close()
        ACTIVE.unlink(missing_ok=True)
        for child, conn in children.items():
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()
        for child in children:
            try:
                child.wait(timeout=.4)
            except sp.TimeoutExpired:
                child.terminate()


def service():
    if os.getuid() != 0 or 'kirin_gnome' not in Path('/proc/cmdline').read_text().split():
        raise SystemExit(1)
    if sp.check_output(['findmnt', '-nro', 'FSTYPE', '/']).strip() != b'tmpfs':
        raise SystemExit(1)
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    SOCK.unlink(missing_ok=True)
    priv = Path('/run/sshd')
    priv.mkdir(exist_ok=True)
    priv.chmod(0o755)

    def finish(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, finish)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(SOCK))
        os.chown(SOCK, 0, 1000)
        os.chmod(SOCK, 0o660)
        server.listen(1)
        while True:
            peer, _ = server.accept()
            with peer:
                try:
                    if not terminal(peer):
                        continue
                    addr = address()
                    if addr:
                        listen(peer, addr)
                    else:
                        peer.sendall(b'Connect Wi-Fi first.\n')
                except (OSError, ValueError, sp.SubprocessError):
                    continue


def request():
    if os.getuid() != 1000 or not os.isatty(0):
        raise SystemExit('local terminal only')
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(30)
        sock.connect(str(SOCK))
        line = sock.recv(256)
        if not line.startswith(b'SSH '):
            raise SystemExit('Connect Wi-Fi first, or check the other terminal.')
        print(line.decode('ascii').strip())
        print('Paired PC only. Ubuntu shell and file transfer. Keep open. Enter stops SSH.', flush=True)
        select.select([sock, sys.stdin], [], [])
        if select.select([sys.stdin], [], [], 0)[0]:
            sys.stdin.readline()
        sock.shutdown(socket.SHUT_WR)
        sock.recv(1)
    print('Diagnostics closed.')


if __name__ == '__main__':
    if sys.argv[1:] == ['service']:
        service()
    elif len(sys.argv) == 1:
        request()
