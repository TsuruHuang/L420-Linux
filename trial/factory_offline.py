"""Only execute RAM binaries. Complete target-native triggers on first boot."""
import stat

FINISH_UNIT=b"""[Unit]
Description=Finish Ubuntu desktop package triggers
ConditionPathExists=/etc/kirin/desktop-pending
After=local-fs.target
Before=display-manager.service apt-daily.service apt-daily-upgrade.service

[Service]
Type=oneshot
ExecStart=/bin/sh /usr/local/lib/kirin/finish-desktop
TimeoutStartSec=180
"""

FINISH_SCRIPT=b"""set -eu
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
test -f /etc/kirin/factory-ready
test -f /etc/kirin/desktop-pending
dpkg --triggers-only --pending
audit=$(dpkg --audit)
test -z "$audit"
for name in desktop wifi bluetooth clock device sound usb; do
    test "$(dpkg-query -W -f='${Status}' kirin-l420-$name)" = 'install ok installed'
done
rm /etc/kirin/desktop-pending
"""


def package_state(plan):
    rows=call('dpkg-query','--admindir='+str(target/'var/lib/dpkg'),'-W',
              r'-f=${Package} ${Version} ${Status}\n').decode().splitlines()
    waiting={}
    versions={}
    for row in rows:
        name,version,status=row.split(' ',2)
        if status=='deinstall ok config-files':
            continue
        if status!='install ok installed':
            waiting[name]=status
        if name.startswith('kirin-l420-'):
            versions[name[11:]]=version
    expected={name:'install ok triggers-pending' for name in
              ('desktop-file-utils','gnome-menus','libglib2.0-0','mailcap')}
    expected.update({name:'install ok triggers-awaited' for name in
                     ('kirin-l420-desktop','kirin-l420-wifi')})
    check(versions==plan['versions'] and waiting==expected,'unexpected package state')


def sharing_policy(action):
    # The rehearsal uses a scratch overlay. Only the real install saves the
    # enrollment derived from the final on-disk partition table.
    enrollment=dict(disk='sdd', sectors=info['size']//512, parts=info['new'],
                    table=hashlib.sha256(table()).hexdigest(), volume=info['volume'],
                    data=info['data_id'], swap=info['swap_id'])
    files=dict(SHARING)
    files['etc/kirin/sharing-enrollment.json']=0o600,json.dumps(enrollment,sort_keys=True).encode()
    for name,(mode,content) in files.items():
        path=target/name
        check(path.parent.resolve()==path.parent and not path.is_symlink(),'sharing file path')
        if action=='install':
            with path.open('xb') as out:
                os.fchmod(out.fileno(),mode)
                out.write(content)
        st=path.lstat()
        check(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==0 and
              stat.S_IMODE(st.st_mode)==mode and path.read_bytes()==content,'sharing file readback')
    for name in ('kshare','kuos'):
        path=target/'usr/local/bin'/name
        dest='/usr/local/lib/kirin/share_control.py'
        if action=='install':
            path.symlink_to(dest)
        check(path.is_symlink() and path.lstat().st_uid==0 and os.readlink(path)==dest,'sharing command')
    for name in ('etc/kirin/shared.json','etc/kirin/uos-home.json','home/ubuntu/Shared',
                 'home/ubuntu/UOS Home','etc/systemd/system/multi-user.target.wants/kirin-shared.service',
                 'etc/systemd/system/kirin-shared.service.wants/kirin-uos-home.service'):
        check(not os.path.lexists(target/name),'sharing must be disabled at install')


def configure(action):
    check(action in ('install','verify') and target.is_mount() and
          target.stat().st_dev!=Path('/').stat().st_dev and
          'VERSION_ID="22.04"' in (target/'usr/lib/os-release').read_text().splitlines(),
          'offline Jammy target')
    plan=json.loads((kit/'plan.json').read_bytes())
    check(plan['target']=='jammy-independent-1' and plan['architecture']=='arm64'
          and set(plan['versions'])==set(plan['packages']),'release')
    etc=target/'etc'
    system=etc/'systemd/system'
    folder=etc/'kirin'
    home=target/'home/ubuntu'
    schemas=str(target/'usr/share/glib-2.0/schemas')
    checker=target/'usr/local/bin/kcheck'
    files={checker:HEALTH,system/'kirin-finish.service':FINISH_UNIT,
           target/'usr/local/lib/kirin/finish-desktop':FINISH_SCRIPT,
           folder/'partition-v1':b'jammy-independent-1\n',
           etc/'gdm3/custom.conf':b'[daemon]\nWaylandEnable=false\nAutomaticLoginEnable=False\n'}
    links={system/name:'/dev/null' for name in plan['masks']}
    links.update({system/'display-manager.service':'/lib/systemd/system/gdm.service',
                  system/'default.target':'/lib/systemd/system/graphical.target',
                  # The early path watch can miss the user's runtime mount.
                  # Ask for the same idempotent unit again at actual login.
                  system/'user@1000.service.wants/kirin-speakers.service':
                      '/etc/systemd/system/kirin-speakers.service'})
    units=dict(plan['enable'])
    units['multi-user']=units.get('multi-user',[])+['kirin-finish.service']
    for group,names in units.items():
        for name in names:
            links[system/(group+'.target.wants')/name]='/etc/systemd/system/'+name
    user_links={home/'bin/kwifi-panel':'/usr/local/bin/kwifi-panel',
                home/'.config/pulse/default.pa':'/usr/local/lib/kirin/default.pa'}
    sssd=system/'multi-user.target.wants/sssd.service'
    online=folder/'online.json'
    pending=folder/'desktop-pending'
    first=folder/'first-login'
    wpa=target/'usr/sbin/wpa_supplicant'
    if action=='install':
        check(not any((target/'home').iterdir()) and not os.path.lexists(folder) and
              not os.path.lexists(etc/'machine-id') and not os.access(wpa,os.X_OK) and
              not any((etc/'ssh').glob('ssh_host_*')) and
              not any(1000<=int(r.split(':')[2])<65534 for r in (etc/'passwd').read_text().splitlines()),
              'not pristine')
        for name in ['machine-id','fstab','crypttab','cloud/cloud-init.disabled']:
            path=etc/name
            path.parent.mkdir(exist_ok=True)
            check(not path.is_symlink(),name)
            path.write_bytes(b'')
        (etc/'hostname').write_text('jammy-desktop\n')
        (etc/'hosts').write_text('127.0.0.1 localhost\n127.0.1.1 jammy-desktop\n')
        call('useradd','--prefix',str(target),'-m','-u','1000','-U','-G',
             'sudo,adm,audio,video,plugdev','-s','/bin/bash','ubuntu')
        packs=[str(kit/(name+'.deb')) for name in sorted(plan['packages'])]
        call('dpkg','--root='+str(target),'--no-triggers','-i',*packs,limit=300)
        call('dpkg-statoverride','--root='+str(target),'--update','--add',
             'root','root','000','/sbin/wpa_supplicant')
        folder.mkdir(exist_ok=True)
        if sssd.is_symlink():
            check(not (etc/'sssd/sssd.conf').exists() and not any((etc/'sssd/conf.d').iterdir())
                  and os.readlink(sssd)=='/lib/systemd/system/sssd.service','SSSD config')
            sssd.unlink()
        check(not os.path.lexists(checker),'check tool already present')
        for path,content in files.items():
            check(not path.is_symlink() and path.parent.resolve()==path.parent,'file path')
            path.write_bytes(content)
        checker.chmod(0o755)
        for path,dest in links.items():
            path.parent.mkdir(exist_ok=True)
            if path.is_symlink():
                path.unlink()
            path.symlink_to(dest)
        for path,dest in user_links.items():
            parent=home
            for part in path.parent.relative_to(home).parts:
                parent=parent/part
                if not parent.exists():
                    parent.mkdir(mode=0o700)
                    os.chown(parent,1000,1000)
                check(parent.resolve()==parent and parent.stat().st_uid==1000,'user directory')
            path.symlink_to(dest)
            os.lchown(path,1000,1000)
        if plan.get('internet',False):
            with online.open('xb') as config:
                os.fchmod(config.fileno(),0o600)
                config.write(b'{"mode":"dhcp"}\n')
        with (etc/'environment').open('a') as out:
            out.write('\nLIBGL_ALWAYS_SOFTWARE=1\nGALLIUM_DRIVER=llvmpipe\nLP_NUM_THREADS=3\n')
        call('glib-compile-schemas',schemas)
        for flag in (pending,first):
            flag.touch(mode=0o600,exist_ok=False)
    package_state(plan)
    check(stat.S_IMODE(checker.stat().st_mode)==0o755,'check tool mode')
    for path,(mode,sha) in plan['assets'].items():
        p=target/path
        check(p.is_relative_to(target) and p.resolve()==p and p.is_file() and p.stat().st_uid==0 and
              stat.S_IMODE(p.stat().st_mode)==mode and hashlib.sha256(p.read_bytes()).hexdigest()==sha,path)
    for path,content in files.items():
        check(path.resolve()==path and path.read_bytes()==content and path.stat().st_uid==0,'policy')
    # Run after package installation so the root-owned lib directory exists.
    sharing_policy(action)
    call('dash','-n',str(target/'usr/local/lib/kirin/finish-desktop'))
    for path,dest in {**links,**user_links}.items():
        check(os.readlink(path)==dest and path.lstat().st_uid==(1000 if path in user_links else 0)
              and (dest=='/dev/null' or (target/dest[1:]).exists()),path.name)
    check(wpa.is_file() and not os.access(wpa,os.X_OK) and not sssd.is_symlink(),'boot guard')
    if plan.get('internet',False):
        check(not online.is_symlink() and online.stat().st_uid==0 and
              stat.S_IMODE(online.stat().st_mode)==0o600 and online.read_bytes()==b'{"mode":"dhcp"}\n',
              'network policy')
    else:
        check(not os.path.lexists(online),'LAN only')
    def setting(schema,key):
        return call('env','GSETTINGS_BACKEND=memory','gsettings','--schemadir',schemas,
                    'get',schema,key).strip()
    check(b'kirin-wifi@l420.local' in setting('org.gnome.shell','enabled-extensions'),'GNOME menu')
    check(setting('org.gnome.desktop.session','idle-delay')==b'uint32 0','blanking')
    check(setting('org.gnome.desktop.interface','enable-animations')==b'false','animations')
    def rows(name):
        return [s.split(':') for s in (etc/name).read_text().splitlines()]
    check([r[2:4] for r in rows('passwd') if r[0]=='ubuntu']==[['1000','1000']] and
          (home.stat().st_uid,home.stat().st_gid)==(1000,1000),'account')
    check({r[0] for r in rows('group') if 'ubuntu' in r[3].split(',')}>=
          {'sudo','adm','audio','video','plugdev'},'groups')
    check(any(r[0]=='ubuntu' and r[1].startswith(('!','*')) for r in rows('shadow')),'locked')
    check(not any(os.path.lexists(p) for p in (home/'.ssh',home/'.codex',home/'.local/share/keyrings',
                                               folder/'authorized_keys')),'private data')
    check(first.is_file() and pending.is_file(),'first boot pending')
