"""Read-only UOS checks for two separate desktop installations. No mount or journal replay."""
import json
import re
import shlex

from lab.build import check
from scripts import inspect_boot, jammy_disk_inspect as disk, system_host
from trial.system_build import replace


def guarded():
    # Preserve the layout, metadata and busy checks. A dirty filesystem is
    # an observation, never a request for recovery or approval to boot.
    probe = replace(disk.PROBE, "folder/'desktop.img'", "folder/'desktop.recovered-02'")
    return replace(probe, "main(json.loads(sys.argv[1]))", r'''
    import re
    meta=read('stat /var/log/syslog')
    length=re.search(r'\bSize:\s+([0-9]+)',meta)
    scope=0
    tags=('started cups scheduler','failed to start cups scheduler',
          'started session','gnome-shell[','gnome-session-binary[','segfault',
          'timed out','out of memory','blocked for more than','systemd-sysctl',
          'started gnome shell','reached target shutdown')
    fragment=b''
    if 'Type: regular' in meta and length and 0<int(length[1])<=4194304:
        data=subprocess.run(['/sbin/debugfs','-R','cat /var/log/syslog',str(path)],
            check=True,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,timeout=20).stdout.lower()
        scope=1
        lines=data.splitlines()
        starts=[i for i,line in enumerate(lines) if b'kernel:' in line and b'command line:' in line]
        if starts and b'kirin_close' in lines[starts[-1]].split():
            scope=2
            fragment=b'\n'.join(lines[starts[-1]:])
    print('KIRIN-LOG',scope,*(fragment.count(t.encode()) for t in tags))
main(json.loads(sys.argv[1]))
''')


STATION = r'''
def main(cfg):
    require(inspect()=={k:v for k,v in cfg.items() if k not in ('home','system','system_size')},'layout')
    d=FOLDER.lstat()
    require(stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==0 and d.st_dev==DATA.stat().st_dev
            and stat.S_IMODE(d.st_mode)==0o700,'directory')
    values=[]
    for which in ('system','home'):
        p=FOLDER/(which+'.img')
        st=p.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==0 and st.st_nlink==1
                and st.st_dev==d.st_dev and stat.S_IMODE(st.st_mode)==0o600
                and st.st_size==cfg['size' if which=='home' else 'system_size']
                and fsid(p)==cfg[which] and not tool('/sbin/losetup','-j',str(p)),'volume')
        def read(op):
            return tool('/sbin/debugfs','-R',op,str(p))
        if which=='system':
            base='/.workstation-v1/'
            values += ['VERSION_ID="24.04"' in read('cat '+base+'usr/lib/os-release').splitlines(),
                       read('cat '+base+'etc/kirin/system-id')==cfg['system'],
                       read('cat '+base+'etc/kirin/workstation-v1')=='1',
                       read('cat '+base+'etc/kirin/workstation-copy')=='1',
                       'Type: regular' in read('stat '+base+'etc/kirin/station.login'),
                       'Type: regular' in read('stat '+base+'usr/bin/gnome-shell')]
        else:
            values += ['Type: regular' in read('stat /kirin-tools-v1/bin/codex')]
    print('KIRIN-STATION-CHECK',*map(int,values))
main(json.loads(sys.argv[1]))
'''


def command(probe, cfg):
    source = system_host.program().split('def verify(')[0] + probe
    compile(source, 'desktop-readback', 'exec')
    request = inspect_boot.SUDO + '-- /usr/bin/python3 -ISB -c ' + shlex.quote(source)
    request += ' ' + shlex.quote(json.dumps(cfg))
    check(len(request) < 8100, 'request size')
    return request


def row(raw, name, keys):
    fields = keys.split()
    match, = re.findall(rb'^KIRIN-' + name.encode() + rb' ((?:\d+ )*\d+)$', raw, re.M)
    return dict(zip(fields, map(int, match.split()), strict=True))


def inspect(run):
    station = run(command(STATION, json.loads(system_host.MANIFEST.read_text())['device']))
    print('Station', row(station, 'STATION-CHECK', 'noble identity ready copy login shell codex'), flush=True)
    cfg = dict(layout=disk.layout(), volume=disk.deploy.blank()[0]['volume'])
    raw = run(command(guarded(), cfg))
    print('Guarded', row(raw, 'CHECK', 'state pending orphan allocated fsck installed marker jammy'))
    print('Guarded log', row(raw, 'LOG', 'scope cups_started cups_failed sessions shell session_manager '
                                        'segfault timeout oom blocked sysctl desktop shutdown'))


if __name__ == '__main__':
    target, secret = disk.deploy.audit.login()
    inspect(inspect_boot.command_runner(target, secret, timeout=420))
