"""Read-only checks from the paired user's real session. Exclude private identifiers."""
import shlex
import sys
from scripts import gnome_client

PROBE = r"""
import os
from pathlib import Path
import subprocess as sp

def check(ok,name):
    if not ok:
        raise SystemExit('Check failed: '+name)
    print('OK',name)

def get(*cmd):
    return sp.check_output(cmd,timeout=10,stderr=sp.DEVNULL).decode().strip()

args=Path('/proc/cmdline').read_text().split()
check(os.getuid()==1000 and 'kirin_noble' in args and 'noresume' in args and
      'kirin_station' not in args and os.uname().release=='5.4.96-arm64-desktop','native L420 boot')
check(Path('/proc/1/comm').read_text().strip()=='systemd','systemd PID 1')
check(get('findmnt','-nro','SOURCE','-M','/').endswith('[/.noble-desktop-v1]') and
      get('findmnt','-nro','SOURCE','-M','/home/ubuntu').startswith('/dev/loop'),'desktop and personal volumes')
check(len(Path('/proc/swaps').read_text().splitlines())==1 and
      all(Path('/sys/class/block/sdd%d/ro'%n).read_text().strip()=='1' for n in (1,2,3,4,6,7)),
      'swap idle and other partitions protected')
check(not os.access('/usr/sbin/wpa_supplicant',os.X_OK) and
      Path('/etc/systemd/system/wpa_supplicant.service').readlink()==Path('/dev/null') and
      Path('/sys/class/net/wlan0/carrier').read_text().strip()=='1' and
      not get('ip','-4','route','show','default'),'vendor wireless link, LAN only')
check(get('systemctl','is-active','display-manager')=='active','login manager')
sid=get('loginctl','show-user','ubuntu','-p','Display','--value')
check(sid and get('loginctl','show-session',sid,'-p','Class','--value')=='user' and
      get('loginctl','show-session',sid,'-p','Type','--value')=='x11','Xorg session')
os.environ.update(XDG_RUNTIME_DIR='/run/user/1000',DBUS_SESSION_BUS_ADDRESS='unix:path=/run/user/1000/bus')
env=get('systemctl','--user','show-environment').splitlines()
check('XDG_CURRENT_DESKTOP=ubuntu:GNOME' in env and
      get('systemctl','--user','is-active','graphical-session.target')=='active','Ubuntu GNOME desktop')
for pkg in ('ubuntu-desktop-minimal','ubuntu-session','gdm3','gnome-shell','gnome-keyring',
            'gnome-control-center','gnome-terminal','nautilus','sudo','apt'):
    check(get('dpkg-query','-W','-f=${db:Status-Status}',pkg)=='installed',pkg)
check((Path.home()/'Documents/Kirin-check-f42e208.txt').read_text().strip()==
      'Kirin Ubuntu GNOME persistence check f42e208','existing test document')
check(not get('dpkg','--audit'),'package database')
print(get('gnome-shell','--version'))
"""

if __name__=='__main__':
    compile(PROBE,'native','exec')
    sys.argv[1:1]=['exec','--command','python3 -ISB -c '+shlex.quote(PROBE)]
    gnome_client.main()
