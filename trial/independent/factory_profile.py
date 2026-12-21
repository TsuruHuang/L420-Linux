"""Install into a pristine chroot only. Called by the offline installer."""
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


def policy(plan):
    for name in plan['masks']:
        path = SYSTEM/name
        if path.is_symlink():
            path.unlink()
        path.symlink_to('/dev/null')
    for name, target in [('display-manager.service','gdm.service'),('default.target','graphical.target')]:
        path = SYSTEM/name
        if path.is_symlink():
            path.unlink()
        path.symlink_to('/lib/systemd/system/'+target)
    sssd = SYSTEM/'multi-user.target.wants/sssd.service'
    if sssd.is_symlink():
        check(not Path('/etc/sssd/sssd.conf').exists() and not any(Path('/etc/sssd/conf.d').iterdir())
              and os.readlink(sssd)=='/lib/systemd/system/sssd.service', 'SSSD config')
        sssd.unlink()
    for target, units in plan['enable'].items():
        folder = SYSTEM/(target+'.target.wants')
        folder.mkdir(exist_ok=True)
        for name in units:
            (folder/name).symlink_to(SYSTEM/name)
    for path,target in LINKS.items():
        relative = path.parent.relative_to(HOME)
        folder = HOME
        for part in relative.parts:
            folder = folder/part
            if not folder.exists():
                folder.mkdir(mode=0o700)
                os.chown(folder,1000,1000)
            check(folder.resolve()==folder and folder.stat().st_uid==1000, folder)
        path.symlink_to(target)
        os.lchown(path,1000,1000)
    run('dpkg-statoverride','--update','--add','root','root','000','/sbin/wpa_supplicant')
    Path('/etc/kirin').mkdir(exist_ok=True)
    if plan.get('internet',False):
        with Path('/etc/kirin/online.json').open('xb') as config:
            os.fchmod(config.fileno(),0o600)
            config.write(b'{"mode":"dhcp"}\n')
    Path('/etc/kirin/partition-v1').write_text('jammy-independent-1\n')
    Path('/etc/gdm3/custom.conf').write_text('[daemon]\nWaylandEnable=false\nAutomaticLoginEnable=False\n')
    with Path('/etc/environment').open('a') as out:
        out.write('\nLIBGL_ALWAYS_SOFTWARE=1\nGALLIUM_DRIVER=llvmpipe\nLP_NUM_THREADS=3\n')
    run('glib-compile-schemas', SCHEMAS)


def verify(plan):
    for path,(mode,sha) in plan['assets'].items():
        p = Path('/')/path
        check(p.is_file() and not p.is_symlink() and p.stat().st_uid==0 and
              stat.S_IMODE(p.stat().st_mode)==mode and hashlib.sha256(p.read_bytes()).hexdigest()==sha,p)
    for name, version in plan['versions'].items():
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
    config=Path('/etc/kirin/online.json')
    if plan.get('internet',False):
        check(not config.is_symlink() and config.stat().st_uid==0 and
              stat.S_IMODE(config.stat().st_mode)==0o600 and
              config.read_bytes()==b'{"mode":"dhcp"}\n','automatic network policy')
    else:
        check(not os.path.lexists(config),'LAN only')
    check(not os.path.lexists('/etc/kirin/authorized_keys'),'no prior key')
    check('kirin-wifi@l420.local' in run('gsettings','get','org.gnome.shell','enabled-extensions'),
          'GNOME menu')
    check(run('gsettings','get','org.gnome.desktop.session','idle-delay')=='uint32 0','blanking')
    check(run('gsettings','get','org.gnome.desktop.interface','enable-animations')=='false','animations')
    check(run('dpkg','--audit')=='','package audit')

    check((HOME.stat().st_uid, HOME.stat().st_gid)==(1000,1000), 'home ownership')
    check(set(run('id','-nG','ubuntu').split()) >=
          {'ubuntu','sudo','adm','audio','video','plugdev'}, 'account groups')
    check(run('passwd','-S','ubuntu').split()[1]=='L','login must be locked')
    check((SYSTEM/'display-manager.service').samefile('/lib/systemd/system/gdm.service') and
          (SYSTEM/'default.target').samefile('/lib/systemd/system/graphical.target'), 'graphical login')
    for path in ['.ssh','.codex','.local/share/keyrings']:
        check(not os.path.lexists(HOME/path),'private data')


def bundle(plan):
    names = {'device','desktop','wifi','sound','usb','bluetooth','clock'}
    check(plan['target']=='jammy-independent-1' and plan['architecture']=='arm64'
          and set(plan['versions'])==set(plan['packages'])==names,'hardware release')
    for name,sha in plan['packages'].items():
        path=PLAN.parent/(name+'.deb')
        check(not path.is_symlink() and path.is_file() and
              hashlib.sha256(path.read_bytes()).hexdigest()==sha,name)
    return [str(PLAN.parent/(name+'.deb')) for name in sorted(names)]


def main():
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',HOME='/root',GSETTINGS_BACKEND='memory',
                      DEBIAN_FRONTEND='noninteractive',LC_ALL='C')
    check(os.getuid()==0 and os.uname().machine=='aarch64' and
          Path('/proc/1/root').stat().st_dev!=Path('/').stat().st_dev and
          'VERSION_ID="22.04"' in Path('/usr/lib/os-release').read_text().splitlines(),
          'fresh offline Jammy root only')
    plan=json.loads(PLAN.read_bytes())
    packages=bundle(plan)
    if sys.argv[1:]==['install']:
        check(not any(Path('/home').iterdir()) and not os.path.lexists('/etc/kirin') and
              not os.path.lexists('/etc/machine-id') and not os.access('/usr/sbin/wpa_supplicant',os.X_OK)
              and not any(Path('/etc/ssh').glob('ssh_host_*')) and
              not any(1000<=int(r.split(':')[2])<65534 for r in Path('/etc/passwd').read_text().splitlines()),
              'not pristine')
        for name in ['machine-id','fstab','crypttab','cloud/cloud-init.disabled']:
            path=Path('/etc')/name
            path.parent.mkdir(exist_ok=True)
            check(not path.is_symlink(),name)
            path.write_bytes(b'')
        Path('/etc/hostname').write_text('jammy-desktop\n')
        Path('/etc/hosts').write_text('127.0.0.1 localhost\n127.0.1.1 jammy-desktop\n')
        run('useradd','-m','-u','1000','-U','-G','sudo,adm,audio,video,plugdev','-s','/bin/bash','ubuntu')
        run('dpkg','-i',*packages)
        policy(plan)
        Path('/etc/kirin/first-login').touch(mode=0o600,exist_ok=False)
    else:
        check(sys.argv[1:]==['verify'],'mode')
    verify(plan)
    check(Path('/etc/kirin/first-login').is_file(),'local password setup pending')


if __name__=='__main__':
    main()
