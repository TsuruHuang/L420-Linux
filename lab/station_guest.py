"""Simulation only. Inject synthetic user data, never package this in the field addon."""
import hashlib
import os
from pathlib import Path
import runpy
import socket
import subprocess as sp
import sys
import threading
import time

assert os.getuid()==0 and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
assert {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'}
assert sys.argv[1:] == ['ttyAMA0']
assert Path('/.kirin-ram/base/run/link-sim').exists()
start=runpy.run_path('/panel/runtime.py')
D=start['D']
P=start['P']
S=start['services']
I=start['install']
RUN=start['RUN']
spec=Path('/panel/case').read_text()
V=runpy.run_path('/panel/vault.py')
secret=b'lab-only-unlock'
payload=b'71716c6162 '+b'3'*64
doc=Path('/home/ubuntu/gnome-note.txt')


def user(command):
    with open('/dev/tty1','rb') as tty:
        sp.run(P['CLIENT']+command,stdin=tty,env=D['ENV'],cwd=doc.parent,check=True,timeout=130)


def exercise():
    start['prepare_pts']()
    I['provision']()
    print('STATION-PACKAGES')
    # The simulated radio helper accepts exactly one fixed ping.
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect('/run/kirin-radio')
        s.sendall(b'ping')
        assert s.recv(4)==b'pong'
    vault=V['LOGIN']
    session=V['open_session'](vault,secret,not vault.exists())
    print('STATION-UNLOCK')
    stop,ready=threading.Event(),threading.Event()
    worker=threading.Thread(target=S['serve'],args=(session,stop,ready))
    worker.start()
    try:
        assert ready.wait(10)
        Path('/.kirin-ram/base/run/link-connected').touch()
        if spec=='write':
            user(['python3','-ISB','/panel/services.py','install','tree'])
            user(['python3','-ISB','/panel/services.py','install','gnome-clocks'])
            user(['python3','-ISB','-c',"""from pathlib import Path
import runpy
Path('gnome-note.txt').write_text('written from ubuntu')
assert runpy.run_path('/panel/services.py')['request'](b'connected 71716c6162 '+b'3'*64)==b'OK'"""])
            assert payload not in vault.read_bytes() and secret not in vault.read_bytes()
        else:
            assert session[1]==payload
            user(['python3','-ISB','-c',"""import runpy
from pathlib import Path
assert Path('gnome-note.txt').read_text()=='written from ubuntu'
r=runpy.run_path('/panel/services.py')['request']
assert r(b'auto')==b'71716c6162 '+b'3'*64
assert r(b'forget')==b'OK'"""])
            assert not V['open_session'](vault,secret)[1]
        assert not sp.check_output(['dpkg','--audit'])
        assert b'tree v' in sp.check_output(['tree','--version'])
        assert Path('/usr/bin/gnome-clocks').is_file()
        print('STATION-USER-PASS')
        start['prepare']()
        P['configure']()
        # Keep verbose output in this VM only.
        def verbose(args, stdin=sp.DEVNULL):
            return sp.Popen(P['CLIENT']+args,cwd=doc.parent,env=D['ENV'],stdin=stdin,
                            start_new_session=True)
        D['display'].__globals__['app']=verbose
        orig=D['run_desktop']
        def run(server):
            def check_desktop():
                for _ in range(600):
                    if (RUN/'started').exists():
                        time.sleep(5)
                        processes=[(p/'comm').read_text().strip() for p in Path('/proc').glob('[0-9]*')
                                   if p.stat().st_uid==1000]
                        if 'gnome-shell' in processes and 'xterm' in processes:
                            print('STATION-GNOME-OK',flush=True)
                            (RUN/'tested').touch()
                        D['display'].__globals__['aborted']=True
                        return
                    time.sleep(.2)
            threading.Thread(target=check_desktop,daemon=True).start()
            orig(server)
        D['display'].__globals__['run_desktop']=run
        D['display']()
        assert (RUN/'tested').exists()
    finally:
        stop.set()
        worker.join()
    print('STATION-'+spec.upper())


try:
    exercise()
except BaseException:
    for p in ['/run/apt-station.log','/run/desktop-X.log']:
        if Path(p).exists():
            print(Path(p).read_text(errors='replace')[-1300:])
    raise
