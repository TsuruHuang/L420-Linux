"""Small, independent System boot extension for a verified Network base."""
import gzip
import io
import json
import stat
import tarfile
from lab.build import Cpio,check
from trial import home_build as home
from trial.build import CACHE as P3, HERE
from scripts.boot_archive import members
from scripts.collect import digest

CACHE=home.net.DIR/'system'
SIZE=32*1024**3
FLAGS=home.FLAGS.replace('rdinit=/home-init','kirin_system rdinit=/system-init')
LESS='8afcfde098723965c4a11981ce09551d0e2da0733db4631415e3aa876ffa858c'


def replace(raw,old,new,count=1):
    check(raw.count(old)==count,'unexpected hook '+repr(old[:30]))
    return raw.replace(old,new)


def addon(spec,base,*,rehearsal=False,managed=False,compare=False,warm=False,link=False,linked=False):
    check(digest(base)==home.net.records('network.json')['network2']['image']['sha256'],'base')
    start=(P3/'wired/kirin-ubuntu-ram.gz').stat().st_size
    with tarfile.open(fileobj=io.BytesIO(members(base[start:])[1]['network.tar'][1])) as src:
        net=src.extractfile('usr/local/sbin/kirin-net').read()
    net=replace(net,b"!=b'tmpfs'",b"!=b'ext4' or not Path('/run/kirin-system-ready').is_file()")
    net=replace(net,b'HERE.mkdir(mode=0o700)',b'''HERE.mkdir(mode=0o700)
    for name in ('host','host.pub'):
        (HERE/name).symlink_to(Path('/etc/kirin')/name)''')
    disk=(HERE/'home_volume.py').read_bytes()
    disk=replace(disk,b'def start(self):',b'def start(self,check_extra,extra):')
    disk=replace(disk,b'        check_image(spec)\n',b'        check_image(spec)\n        check_extra(spec)\n',2)
    disk=replace(disk,b"command('e2fsck','-f','-n',str(IMAGE))",b"""command('e2fsck','-f','-n',str(IMAGE))
        command('e2fsck','-f','-n',str(extra))""")
    console=(HERE/'console.sh').read_bytes()
    console=replace(console,b'= tmpfs',b'= ext4')
    console=replace(console,b'Kirin RAM trial',b'Kirin System')
    console=replace(console,b'root: tmpfs',b'root: ext4')
    console=replace(console,b'    test ! -x /run/kirin-private',b'''    test ! -x /.kirin-ram
    test -f /run/kirin-system-ready
    if test -x "$HOME/kirin-tools-v1/bin/codex"; then
        export PATH="$PATH:$HOME/kirin-tools-v1/bin:$HOME/kirin-tools-v1/codex-path"
        export GIT_TEMPLATE_DIR="$HOME/kirin-tools-v1/templates" GIT_PAGER=cat
    fi''')
    console=replace(console,b'System files are temporary.',b'System files persist too. /tmp and /run are temporary.')
    less=(CACHE/'less.deb').read_bytes()
    check(digest(less)==LESS,'less.deb')
    files={'etc/kirin/home.json':json.dumps(spec).encode(),
           'usr/local/sbin/kirin-home':disk,
           'usr/local/sbin/kirin-net':net,
           'usr/local/sbin/kirin-init':(HERE/'terminal_init.py').read_bytes(),
           'usr/local/sbin/kirin-system':(HERE/'system_init.py').read_bytes(),
           'usr/local/bin/kirin-console':console,'run/less.deb':less}
    check(not linked or (managed and not warm),'isolated System requires supervision')
    check(not warm or managed,"preload requires supervised session")
    check(not link or rehearsal,'network isolation is RAM-only')
    check(sum((managed,rehearsal,compare))<=1,'conflicting modes')
    if managed:
        init='usr/local/sbin/kirin-init'
        terminal=files[init]
        start=terminal.index(b"    if 'kirin_remote' in args:",terminal.index(b'def interactive(tty):'))
        end=terminal.index(b'    while True:',start)
        terminal=terminal[:start]+terminal[end:]
        files[init]=replace(terminal,b'    reader, writer = os.pipe()',b'''    if 'kirin_remote' in args:
        import subprocess
        from pathlib import Path
        print('KIRIN NET - Starting network devices before the prompt.',flush=True)
        state='Local terminal. Wi-Fi unavailable.'
        try:
            net=subprocess.Popen(['/usr/bin/python3','-I','-B','-u','/usr/local/sbin/kirin-net'],
                                 stdin=subprocess.DEVNULL,start_new_session=True)
            for _ in range(100):
                if net.poll() is not None:
                    break
                if Path('/run/kirin-radio').is_socket():
                    state='Wi-Fi ready. Type wifi to connect.'
                    break
                time.sleep(.2)
            else:
                state='Network still starting. Local terminal ready.'
        except OSError:
            pass
        if tty=='tty1':
            print('\\033[2J\\033[H',end='')
        print('KIRIN NET - '+state,flush=True)
    reader, writer = os.pipe()''')
        path='usr/local/sbin/kirin-system'
        src=files[path].split(b"if __name__=='__main__':")[0]
        src=replace(src,b"    for name in ('dev','sys','proc','home/ubuntu'):",
                    b"\n\ndef bind_session():\n    for name in ('dev','sys','proc','home/ubuntu'):")
        src=replace(src,b"    volume.close()",b"""    if volume.writable:
        S['clean_ext4'](system,spec['system'])
    volume.close()""")
        supervisor=(HERE/'managed.py').read_text().encode()
        if warm:
            # Same preload as the B rehearsal, before opening the Data volume.
            reference=(HERE/'compare.py').read_text()
            radio=reference[reference.index('def preload():'):reference.index('def owners(')]
            supervisor=b"holder=S['HOLDER']\n"+radio.encode()+replace(supervisor,b'        prepare()',
                b"""        S['check_layout'](spec)
        print('KIRIN SYSTEM - Preparing radio in RAM.',flush=True)
        require(preload()==('SIM' if spec['disk']=='vda' else 'UP'),'radio')
        prepare()""")
        files[path]=src+supervisor
    if rehearsal or compare:
        files['usr/local/sbin/kirin-system-base']=files['usr/local/sbin/kirin-system']
        files['usr/local/sbin/kirin-system']=(HERE/'system_guard.py').read_bytes()
        # Preserve the exact ending of the tested archive across Git checkouts.
        files['usr/local/sbin/kirin-copy']=(HERE/'ram_copy.py').read_text().rstrip().encode()+b'\r\n'
    if link or linked:
        files['usr/local/sbin/kirin-stack']=(HERE/'network.py').read_text().encode()
        files['usr/local/sbin/kirin-login']=(HERE/'link_login.py').read_text().encode()
        init='usr/local/sbin/kirin-init'
        terminal=replace(files[init],b"    if 'kirin_ethernet' in args:",b"    if False:")
        files[init]=replace(terminal,b"'/usr/local/sbin/kirin-net'",b"'/.kirin-ram/base/usr/local/sbin/kirin-login'")
        path='usr/local/sbin/kirin-system'
    if linked:
        login='usr/local/sbin/kirin-login'
        files[login]=replace(files[login],b"    print('KIRIN LINK - Type wifi to connect.',flush=True)",
                             b"    Path('/run/link-ready').touch(exist_ok=False)")
        files[init]=replace(files[init],b"if Path('/run/kirin-radio').is_socket():",
                            b"if Path('/run/link-ready').is_file():")
        files['usr/local/sbin/kirin-home']=replace(disk,b"'loop busy'",b"'loop busy home'")
        src=replace(files[path],b"'loop busy'",b"'loop busy system'")
        src=replace(src,b'        prepare()',b'        start_isolated()\n        prepare()')
        src=replace(src,b'            bind_session()',b'            bind_session()\n            bridge()')
        src=replace(src,b'            close()',b'            seal()\n            close()')
        src=replace(src,b"        require(launch(tty)==0,'session exit')",
                    b"        require(launch(tty)==0,'session exit')\n        record_session()")
        src=replace(src,b'for supervised System.',b'for System - isolated Wi-Fi, files persist.')
        files[path]=(HERE/'link_ram.py').read_text().encode()+b'\n'+replace(
            src,b'def launch(tty):',(HERE/'linked.py').read_text().encode()+b'\ndef launch(tty):')
    if link:
        guard=replace(files[path],b'    copy_to_ram()',b'''    S['check_layout'](spec)
    start_link(spec['disk']=='vda')
    copy_to_ram()''')
        guard=replace(guard,b"    console=root/",b"    bridge()\n    console=root/")
        guard=replace(guard,b'    v2[\'drain\']()',b'''    connected=Path('/run/link-connected').exists()
    login=Path('/run/link-login')
    print('KIRIN LINK - LAN',int(connected),'SSH',int(login.exists() and login.read_text()=='ok'),flush=True)
    v2['drain']()''')
        guard=replace(guard,b'    print(\'KIRIN TEST PASS - Both RAM copies closed cleanly.\',flush=True)',
                      b'''    print('KIRIN TEST PASS - RAM closed.', 'Wi-Fi verified.' if connected else 'Offline only.',flush=True)''')
        files[path]=(HERE/'link_ram.py').read_text().encode()+b'\n'+guard
    if compare:
        init='usr/local/sbin/kirin-init'
        terminal=replace(files[init],b"    if 'kirin_remote' in args:",b"    if 'kirin_remote' in args and os.environ.get('KIRIN_CASE')=='B':")
        terminal=replace(terminal,b"    if 'kirin_ethernet' in args:",b"    if False:")
        files[init]=replace(terminal,b"            print('Session ended:",b"            if status: raise RuntimeError('console exit')\n            print('Session ended:")
        path='usr/local/sbin/kirin-system'
        guard=files[path]
        start=guard.index(b'    body=console.read_bytes()')
        end=guard.index(b'    # enter()')
        automatic=b'''    body=console.read_bytes()
    if os.environ['KIRIN_CASE']=='A':
        anchor=b"printf '"
        require(body.count(anchor)==1,'console input')
        console.write_bytes(body.split(anchor)[0]+b"echo 'KIRIN CHECK - Automatic console. No commands needed.'\\nprintf 1 >&3\\nexec 3>&-\\nsleep 12\\n")
'''
        files[path]=guard[:start]+automatic+guard[end:guard.index(b'def main(tty):')]+(HERE/'compare.py').read_text().encode()
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w') as out:
        for name,data in files.items():
            m=tarfile.TarInfo(name)
            m.size=len(data)
            m.mode=0o600 if name.startswith('etc/') else 0o644
            out.addfile(m,io.BytesIO(data))
    early=(HERE/'early.sh').read_bytes()
    anchor=b'test -x /newroot/sbin/init'
    early=replace(early,anchor,b'tar --numeric-owner -xpf /network.tar -C /newroot\n'
                  b'tar --numeric-owner -xpf /system.tar -C /newroot\n'+anchor)
    early=replace(early,b'/usr/local/sbin/kirin-init',b'/usr/local/sbin/kirin-system')
    early=replace(early,b'Starting Ubuntu in RAM',b'Preparing Ubuntu System')
    c=Cpio()
    c.add('system.tar',buf.getvalue(),stat.S_IFREG|0o600)
    c.add('system-init',early)
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(c.raw),mtime=0)
