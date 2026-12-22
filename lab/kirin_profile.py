"""Guest-only checks inside the new QEMU filesystem. Never ship this file in a package."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess as sp
import sys

PLAN = Path('/run/plan.json')
SYSTEM = Path('/etc/systemd/system')
HOME = Path('/home/ubuntu')
LINKS = {HOME/'bin/kwifi-panel':'/usr/local/bin/kwifi-panel',
         HOME/'.config/pulse/default.pa':'/usr/local/lib/kirin/default.pa'}
SCHEMAS = '/usr/share/glib-2.0/schemas'


def check(ok, label):
    if not ok:
        raise ValueError(str(label))


def run(*args):
    return sp.check_output(args, timeout=100, text=True, stdin=sp.DEVNULL).strip()


def verify(plan, upgraded=False):
    for path,(mode,sha) in plan['assets'].items():
        p = Path('/')/path
        if upgraded and path == 'usr/local/bin/kdual':
            sha = plan['upgrade']
        check(p.is_file() and not p.is_symlink() and p.stat().st_uid==0 and
              stat.S_IMODE(p.stat().st_mode)==mode and hashlib.sha256(p.read_bytes()).hexdigest()==sha,p)
    for name, version in plan['versions'].items():
        if upgraded and name == 'desktop':
            version = '1.0-2'
        check(run('dpkg-query','-W','-f=${Status} ${Version}','kirin-l420-'+name)
              == 'install ok installed '+version, name)
    for name in plan['masks']:
        check(os.readlink(SYSTEM/name)=='/dev/null',name)
    for target, units in plan['enable'].items():
        for name in units:
            check((SYSTEM/(target+'.target.wants')/name).samefile(SYSTEM/name),name)
    for path,target in LINKS.items():
        check(path.samefile(target) and path.lstat().st_uid==1000,path)
    check(not os.access('/usr/sbin/wpa_supplicant',os.X_OK) and
          not (SYSTEM/'multi-user.target.wants/sssd.service').is_symlink(), 'boot guard')
    check(not Path('/etc/kirin/online.json').exists() and not Path('/etc/kirin/authorized_keys').exists(),
          'no prior network or key')
    check('kirin-wifi@l420.local' in run('gsettings','get','org.gnome.shell','enabled-extensions'),
          'GNOME menu')
    check(run('gsettings','get','org.gnome.desktop.session','idle-delay')=='uint32 0','blanking')
    check(run('gsettings','get','org.gnome.desktop.interface','enable-animations')=='false','animations')
    check(run('dpkg','--audit')=='','package audit')
    check((HOME/'user-setting').read_bytes()==b'preserve\n','user setting')


def main():
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',HOME='/root',GSETTINGS_BACKEND='memory',
                      DEBIAN_FRONTEND='noninteractive',LC_ALL='C')
    plan = json.loads(PLAN.read_bytes())
    if sys.argv[1:] == ['install']:
        check(os.getuid()==0 and 'jammy_lab_create' in Path('/proc/cmdline').read_text().split()
              and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
              and not Path('/etc/kirin').exists() and not HOME.exists(), 'only fresh VM')
        sp.run(['/usr/bin/python3','-ISBu','/run/profile.py','install'],check=True)
        with (HOME/'user-setting').open('xb') as f:
            f.write(b'preserve\n')
        os.chown(HOME/'user-setting',1000,1000)
        verify(plan)
        run('dpkg','-i','/run/upgrade.deb')
        verify(plan,True)
        run('dpkg','-i','/run/desktop.deb')
    else:
        check(sys.argv[1:]==['verify'], 'mode')
        sp.run(['/usr/bin/python3','-ISBu','/run/profile.py','verify'],check=True)
    verify(plan)


if __name__=='__main__':
    main()
