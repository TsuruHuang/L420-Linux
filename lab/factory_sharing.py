"""Exercise the installed sharing controls inside the isolated factory guest."""
import json
import os
from pathlib import Path
import runpy
import subprocess as sp
import sys
from types import SimpleNamespace


def exercise():
    assert 'factory_share_lab' in Path('/proc/cmdline').read_text().split()
    assert b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
    assert set(os.listdir('/sys/class/net')) == {'lo'}
    assert sp.check_output(['findmnt','-nro','SOURCE','-M','/']).strip() == b'/dev/vda8'

    lib = Path('/usr/local/lib/kirin')
    modules = {'shared.py': {'__name__':'lab_shared'}, 'uos_home.py': runpy.run_path(str(lib/'uos_home.py'))}
    data = (lib/'shared.py').read_text().replace('sdd','vda').replace(
        "Path('/sys/power/resume').read_text()", "(Path('/sys/power/resume').read_text() "
        "if Path('/sys/power/resume').exists() else '0:0')")
    exec(compile(data,'lab-shared','exec'),modules['shared.py'])
    s,h = (SimpleNamespace(**api) for api in modules.values())
    cli = runpy.run_path(str(lib/'share_control.py'))
    cfg = json.loads(cli['ENROLLMENT'].read_bytes())
    cfg['disk'] = 'vda'
    preview = Path('/run/initramfs/etc/kirin/preview.json')
    preview.parent.mkdir(parents=True)
    preview.write_text(json.dumps({key:cfg[key] for key in ('disk','parts','swap','volume')}))
    trusted=h.trusted
    home_globals = h.operate.__globals__
    home_globals.update(
        trusted=lambda path,mode: json.dumps(cfg).encode() if path==cli['ENROLLMENT'] else trusted(path,mode),
        library=lambda record: s,
    )
    h.trusted=home_globals['trusted']
    cli['main'].__globals__['load']=lambda name: s if name=='shared.py' else h
    run = s.run
    units = {cli['SHARED_UNIT']:(cli['SHARED_WANT'],s.main), h.UNIT:(h.WANT,h.operate)}
    active = set()

    def systemctl(*args):
        action,*names = args
        if '--now' in names:
            names.remove('--now')
            systemctl('stop',*names)
        for name in names:
            link, service = units[name]
            if action == 'start' and name not in active:
                service('open')
                active.add(name)
            if action == 'stop' and name in active:
                service('close')
                active.remove(name)
            if action == 'enable' and not link.is_symlink():
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(Path('/etc/systemd/system')/name)
            if action == 'disable':
                link.unlink(missing_ok=True)

    def command(*args):
        if args[0] == 'systemctl':
            return systemctl(*args[1:])
        return run(*args)

    modules['shared.py']['run'] = s.run = command
    home_globals['subprocess'] = SimpleNamespace(run=lambda args, **kw: systemctl(*args[1:]))

    def control(name, action):
        sys.argv = ['/usr/local/bin/'+name, action]
        cli['main']()

    def data_protected():
        assert Path('/sys/class/block/vda5/ro').read_text().strip() == '1'
        assert not s.data_rows(Path('/dev/vda5'))

    assert run('runuser','-u','ubuntu','--','cat','/etc/kirin/factory-ready') == cfg['volume']
    for name,status in (('kshare','Shared:'),('kuos','UOS Home:')):
        assert Path('/usr/local/bin',name).resolve() == lib/'share_control.py'
        assert run('/usr/local/bin/'+name,'status').startswith(status+' off | autostart: off')
    data_protected()
    assert not cli['SHARED_WANT'].exists() and not h.WANT.exists()

    control('kshare','on')
    assert s.PUBLIC.is_mount() and not h.TARGET.is_mount()
    control('kshare','off')
    data_protected()
    control('kuos','on')
    assert s.PUBLIC.is_mount() and h.TARGET.is_mount() and h.WANT.is_symlink()
    run('runuser','-u','ubuntu','--','/usr/bin/python3','-ISB','-c', '''from pathlib import Path
share = Path('/home/ubuntu/Shared')
home = Path('/home/ubuntu/UOS Home')
assert (home/'original').read_text() == 'uos data'
assert (home/'Shared').samefile(share)
(share/'sample').write_text('ubuntu')
assert (home/'Shared/sample').read_text() == 'ubuntu'
(home/'Shared/sample').write_text('uos')
assert (share/'sample').read_text() == 'uos'
''')
    control('kuos','off')
    assert s.PUBLIC.is_mount() and not h.TARGET.is_mount() and not h.WANT.is_symlink()
    control('kuos','on')
    assert (s.PUBLIC/'sample').read_text() == 'uos'
    control('kshare','off')
    data_protected()
    assert not active and not cli['SHARED_WANT'].is_symlink() and not h.WANT.is_symlink()
    print('FACTORY-SHARING-OK',flush=True)


if __name__ == '__main__':
    exercise()
