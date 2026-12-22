"""Local-only profile and offline package operations. No shell commands from clients."""
import os
from pathlib import Path
import runpy
import socket
import struct
import sys
import threading

SOCKET = '/run/station.sock'
LAN = Path('/run/desktop-lan')
SAVED = Path('/run/station-saved')
AUTO = Path('/run/station-auto')
CATALOG = {
    'tree': (), 'zip': (), 'unzip': (),
    'htop': ('libnl-genl-3-200','libnl-3-200'),
    'jq': ('libonig5','libjq1'),
    'gnome-clocks': (),
    'gnome-characters': ('gjs',),
    'eog': ('libexempi8','libexif12','libhandy-1-0','libpeas-common','libpython3.12t64',
            'libpeas-1.0-0','gir1.2-gtk-3.0','gir1.2-peas-1.0','librsvg2-common','webp-pixbuf-loader')
}


def mark(path,enabled):
    if enabled:
        path.touch(mode=0o644)
    else:
        path.unlink(missing_ok=True)


def serve(session, stop, ready):
    save, record = session
    mark(SAVED, bool(record))
    mark(AUTO, bool(record))
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(SOCKET)
        os.chown(SOCKET,0,1000)
        os.chmod(SOCKET,0o660)
        listener.listen(4)
        listener.settimeout(.35)
        ready.set()
        while not stop.is_set():
            try:
                client,_ = listener.accept()
            except socket.timeout:
                continue
            with client:
                try:
                    pid,uid,_=struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                    if uid!=1000:
                        continue
                    client.settimeout(4)
                    message=client.makefile('rb').readline(150)
                    if not message.endswith(b'\n'):
                        continue
                    action,_,value=message[:-1].partition(b' ')
                    result=b'OK'
                    if action==b'install':
                        name=value.decode('ascii')
                        if name not in CATALOG:
                            continue
                        if stop.is_set():
                            break
                        runpy.run_path('/panel/install.py')['install'](*CATALOG[name],name)
                    elif os.readlink(f'/proc/{pid}/fd/0')!='/dev/tty1':
                        continue
                    elif action==b'auto' and AUTO.is_file():
                        AUTO.unlink()
                        result=record
                    elif action==b'forget':
                        save(b'')
                        record=b''
                        mark(SAVED,False)
                        mark(AUTO,False)
                    elif action==b'connected' and Path('/.kirin-ram/base/run/link-connected').exists():
                        mark(LAN,True)
                        if value:
                            save(value)
                            record=value
                            mark(SAVED,True)
                    else:
                        continue
                    client.sendall(result+b'\n')
                except Exception:
                    try:
                        client.sendall(b'FAILED\n')
                    except OSError:
                        pass


def request(data):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(1560)
        s.connect(SOCKET)
        s.sendall(data+b'\n')
        return s.makefile('rb').readline(180).rstrip(b'\n')


def cli(args):
    if not args or args==['list']:
        print('Ubuntu offline packages  /  apps install NAME')
        print('  '.join(CATALOG))
        return 0
    if len(args)!=2 or args[0]!='install' or args[1] not in CATALOG:
        print('Run apps list to see available packages.')
        return 2
    print('Installing from the verified offline package cache. Keep power connected.',flush=True)
    if request(b'install '+args[1].encode())==b'OK':
        print('Installed:',args[1])
        return 0
    print('Install failed. Check local package status before retrying.')
    return 1


if __name__=='__main__':
    sys.exit(cli(sys.argv[1:]))
