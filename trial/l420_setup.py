"""One-time configuration in the new, authenticated Ubuntu tree. No host home mounted."""
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys

base = Path(sys.argv[1])
if (os.getuid()!=0 or base!=Path('/system-volume/.noble-desktop-v1.new') or
        not (base/'proc').is_mount() or not (base/'dev').is_mount() or
        'kirin_noble' not in Path('/proc/cmdline').read_text().split()):
    raise SystemExit('wrong installation root')
password = sys.stdin.buffer.readline(130)
if not (11<=len(password)<=129 and password.endswith(b'\n') and all(32<=c<=126 for c in password[:-1])):
    raise SystemExit('login input')


def inside(*args, data=None):
    sp.run(['chroot',str(base),*args],input=data,check=True,timeout=50,
           env=dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root'))


def write(name,data,mode=0o644):
    path = base/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.unlink(missing_ok=True)
    path.write_text(data)
    path.chmod(mode)


def link(path,to):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.unlink(missing_ok=True)
    path.symlink_to(to)


write('etc/hostname','kirin-desktop\n')
write('etc/hosts','127.0.0.1 localhost\n127.0.1.1 kirin-desktop\n::1 localhost ip6-localhost\n')
write('etc/machine-id','')
write('etc/fstab','# Volumes are verified and mounted before systemd starts.\n')
write('etc/crypttab','')
units = base/'etc/systemd/system'
for unit in ('wpa_supplicant.service wpa_supplicant@.service wpa_supplicant-wired@.service '
             'wpa_supplicant-nl80211@.service dbus-fi.w1.wpa_supplicant1.service '
             'udisks2.service fwupd.service fwupd-refresh.timer lvm2-monitor.service '
             'lvm2-pvscan@.service mdmonitor.service fstrim.timer swap.target '
             'systemd-hibernate-resume@.service sleep.target suspend.target hibernate.target '
             'hybrid-sleep.target suspend-then-hibernate.target ssh.service ssh.socket '
             'NetworkManager-wait-online.service systemd-timesyncd.service apt-daily.timer '
             'apt-daily-upgrade.timer').split():
    link(units/unit,'/dev/null')
inside('dpkg-statoverride','--update','--add','root','root','000','/usr/sbin/wpa_supplicant')
write('etc/NetworkManager/conf.d/99-kirin.conf',
      '[keyfile]\nunmanaged-devices=*\n[connectivity]\nenabled=false\n')
write('etc/systemd/logind.conf.d/90-kirin.conf',
      '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleSuspendKey=ignore\n')
write('etc/udev/rules.d/99-kirin-storage.rules',
      'SUBSYSTEM=="block", ENV{UDISKS_IGNORE}="1", ENV{SYSTEMD_READY}="0"\n')
write('etc/gdm3/custom.conf','[daemon]\nWaylandEnable=false\n')
(base/'home/ubuntu').mkdir(mode=0o755)
inside('useradd','-M','-u','1000','-U','-G','sudo,adm,audio,video,plugdev','-s','/bin/bash',
       '-c','Ubuntu','ubuntu')
inside('chpasswd',data=b'ubuntu:'+password)
del password
if not any(line.startswith('sshd:') for line in (base/'etc/passwd').read_text().splitlines()):
    inside('useradd','-r','-M','-d','/run/sshd','-s','/usr/sbin/nologin','sshd')
shutil.copytree('/payload',base,dirs_exist_ok=True)
shutil.copytree('/vendor',base/'vendor',symlinks=True)
for name,dest,mode in (
    ('etc/kirin/controller','etc/kirin/controller',0o600),
    ('etc/kirin/authorized_keys','etc/kirin/authorized_keys',0o644),
    ('etc/pam.d/sshd','etc/pam.d/sshd',0o644),
    ('usr/sbin/sshd','usr/local/lib/kirin/sshd',0o755)):
    shutil.copyfile('/'+name,base/dest)
    (base/dest).chmod(mode)
write('etc/systemd/system/kirin-debug.service',
      '[Unit]\nDescription=Local terminal request for paired SSH\nAfter=local-fs.target\n'
      '[Service]\nExecStart=/usr/bin/python3 -ISB /usr/local/lib/kirin/debug.py service\n'
      'Restart=on-failure\nRestartSec=10\n')
link(units/'multi-user.target.wants/kirin-debug.service','../kirin-debug.service')
