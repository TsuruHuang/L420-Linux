"""Root supervisor inside the private workstation mount namespace only."""
import os
from pathlib import Path
import runpy
import stat
import subprocess as sp
import sys
import threading
sys.path.append('/usr/lib/python3/dist-packages')

install=runpy.run_path('/panel/install.py')
services=runpy.run_path('/panel/services.py')
D=runpy.run_path('/panel/gnome.py')
P=D['P']
RUN=D['RUN']


def graphics_access():
    node=Path('/dev/dri/renderD128')
    if node.exists():
        attrs=node.lstat()
        if (stat.S_ISCHR(attrs.st_mode) and os.major(attrs.st_rdev)==226 and
                os.minor(attrs.st_rdev)==128 and attrs.st_uid==0 and
                stat.S_IMODE(attrs.st_mode)==0o600 and
                Path('/sys/class/drm/renderD128/device').samefile('/sys/class/drm/card0/device')):
            os.chown(node,1000,0)
            return node
    return None


def prepare():
    for name in ['fd','stdin','stdout','stderr']:
        link=Path('/dev')/name
        if not os.path.lexists(link):
            link.symlink_to('/proc/self/fd'+{'fd':'','stdin':'/0','stdout':'/1','stderr':'/2'}[name])
    RUN.mkdir(mode=0o700)
    os.chown(RUN,1000,1000)
    for path in ('/run/udev/data','/var/lib/xkb','/etc/X11','/tmp/.X11-unix'):
        Path(path).mkdir(parents=True,exist_ok=True)
    Path('/tmp/.X11-unix').chmod(0o1777)
    D['configure_gnome']()


def main():
    if not install['checked']() or sys.argv[1:]!=['tty1']:
        raise SystemExit('station only')
    prepare_pts()
    install['provision']()
    session=runpy.run_path('/panel/vault.py')['unlock']()
    if session is None:
        return
    prepare()
    stop,ready=threading.Event(),threading.Event()
    worker=threading.Thread(target=services['serve'],args=(session,stop,ready))
    worker.start()
    try:
        if not ready.wait(6):
            raise RuntimeError('local services')
        while True:
            render=None
            try:
                for name in ('ready','started','leave','open','local-bus'):
                    (RUN/name).unlink(missing_ok=True)
                P['configure']()
                render=graphics_access()
                D['display']()
            except Exception as error:
                print('GNOME STOP',type(error).__name__,str(error)[:75],flush=True)
            finally:
                if render:
                    os.chown(render,0,0)
            if P['console']()!='gui':
                break
    finally:
        stop.set()
        worker.join()
        os.sync()


def prepare_pts():
    pts=Path('/dev/pts')
    pts.mkdir(exist_ok=True)
    if not pts.is_mount():
        sp.run(['mount','-t','devpts','devpts',pts,'-o','gid=5,mode=620'],check=True)


if __name__=='__main__':
    main()
