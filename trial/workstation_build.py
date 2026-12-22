"""New GNOME entry over the linked supervisor. Never overwrite an enrolled volume."""
import gzip
import io
import json
import stat
import tarfile
from pathlib import Path

from lab.build import Cpio, check
from scripts.boot_archive import members
from scripts.collect import digest
from scripts import workstation_stage as stage
from trial import system_build as system

HERE = system.HERE
FLAGS = system.FLAGS.replace('rdinit=/system-init','kirin_station rdinit=/station-init')
LOCK = 'dc89f4aaafeeea6a95e05b3835f56c4533b88f8866e7192b62d97ccb2c980af7'
SWITCH = """def switch_tree():
    global root
    require('kirin_station' in Path('/proc/cmdline').read_text().split(), 'station boot')
    container = root
    target = container/'.workstation-v1'
    if not target.exists():
        require(not target.is_symlink() and
                os.statvfs(root).f_bavail * os.statvfs(root).f_frsize > 1650*1024**2, 'station space')
        partial = container/'.workstation-v1.new'
        partial.mkdir(mode=0o700)
        excluded = {partial.name,'lost+found','panel','run','tmp','sys','dev','proc','home','.kirin-ram'}
        cmd('cp','-ax','--',*(str(p) for p in container.iterdir() if p.name not in excluded),str(partial))
        for d in ('panel','run','tmp','sys','dev','proc','home','home/ubuntu','.kirin-ram','.kirin-ram/base'):
            (partial/d).mkdir(mode=0o700 if d.startswith('.') else 0o755)
        (partial/'etc/kirin/workstation-copy').write_text('1'+chr(10))
        partial.chmod(0o755)
        os.sync()
        partial.rename(target)
        os.sync()
    for part in ('','panel','dev','proc','sys','home','home/ubuntu','tmp','run','.kirin-ram','.kirin-ram/base'):
        p=target/part
        require(p.resolve()==p and p.is_dir() and p.stat().st_uid==0 and
                not p.stat().st_mode & 0o022 and p.stat().st_dev==container.stat().st_dev,'station path')
    require((target/'etc/kirin/system-id').read_text().strip()==spec['system'] and
            (target/'etc/kirin/workstation-copy').read_text().strip()=='1','station marker')
    mount(target,'--bind',str(target))
    root=target
    mount(root/'panel','--bind','/panel')
    cmd('mount','-o','remount,bind,ro,nosuid,nodev','/panel',str(root/'panel'))


"""


def supervisor(src, fixture):
    def sub(a,b):
        nonlocal src
        src=system.replace(src,a.encode(),b.encode())
    sub('def launch(tty):',SWITCH+'def launch(tty):')
    sub('print(exc.stderr[-500:]', 'print((exc.stderr or b"")[-500:]')
    sub("            report('KIRIN SESSION STOP',e)\n            os._exit(1)",
        "            try:\n                report('KIRIN SESSION STOP',e)\n            finally:\n                os._exit(1)")
    sub('            bind_session()', '            switch_tree()\n            bind_session()')
    sub("cmd('findmnt','-nro','SOURCE','/')==loop", "cmd('findmnt','-nro','SOURCE','--nofsroot','/')==loop")
    sub("    T['interactive'](tty)", """    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', HOME='/root', LC_ALL='C.UTF-8')
    subprocess.run(['python3','-ISBu','/panel/start.py',tty],check=True)""")
    if fixture:
        sub("'sysroot','run','tmp','home'", "'sysroot','run','tmp','home','panel'")
    else:
        sub("    if {p.name for p in root.iterdir()}=={'lost+found'}:",
            "    require((root/'etc/kirin/initialized').is_file(),'enrolled system only')\n    if False:")
    return src


def tar_bytes(files):
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w') as out:
        for key,(mode,data) in sorted(files.items()):
            member=tarfile.TarInfo(key)
            member.size,member.mode=len(data),mode
            out.addfile(member,io.BytesIO(data))
    return buf.getvalue()


def payload():
    raw=(stage.CACHE/'packages.json').read_bytes()
    check(digest(raw)==LOCK,'package lock')
    records=json.loads(raw)
    files={}
    for name, rec in records.items():
        data=(stage.POOL/(name+'.deb')).read_bytes()
        check(digest(data)==rec['SHA256'],'package mismatch '+name)
        files['panel/offline/'+name+'.deb']=(0o644,data)
    names=sorted(set(records)-set(stage.EXTRA))
    check(len(names)==380,'desktop set')
    files['panel/packages.json']=(0o644,json.dumps(names).encode())
    return files


def addon(cfg, base, support):
    fixture=cfg['disk']=='vda'
    original=system.addon(cfg,base,managed=True,linked=True)
    archive=members(original)[1]
    files={}
    with tarfile.open(fileobj=io.BytesIO(archive['system.tar'][1])) as tar:
        for m in tar:
            files[m.name]=(m.mode,tar.extractfile(m).read())
    key='usr/local/sbin/kirin-system'
    files[key]=(0o644,supervisor(files[key][1],fixture))
    # Wi-Fi success does not authorize an SSH login. The local debug terminal controls that.
    mode,code=files[key]
    start=code.index(b'    for _ in range(80):',code.index(b'def request_login'))
    code=code[:start]+b'    return True\n\n\n'+code[code.index(b'def bridge():',start):]
    files[key]=(mode,code)
    if not fixture:
        check(system.home.PARTS==cfg['parts'] and cfg['disk']=='sdd' and
              cfg['size']==system.home.SIZE and cfg['system_size']==system.SIZE,'enrollment')
    files['panel/install.py']=(0o644,(HERE/'workstation_install.py').read_bytes())
    files.update({'panel/'+name:(0o644,data) for name,data in support.items()})
    entry=archive['system-init'][1].replace(b'1200M',b'2400M')
    entry=system.replace(entry,b'test -x /newroot/sbin/init',
        b'grep -qw kirin_station /proc/cmdline\ntar --numeric-owner -xpf /packages.tar -C /newroot\n'
        b'cat /newroot/etc/kirin/authorized_keys > /newroot/panel/debug.pub\ntest -x /newroot/sbin/init')
    c=Cpio()
    c.add('system.tar',tar_bytes(files),stat.S_IFREG|0o600)
    c.add('station-init',entry)
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(c.raw),mtime=0)


def package_layer():
    c=Cpio()
    c.add('packages.tar',tar_bytes(payload()),stat.S_IFREG|0o600)
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(c.raw),compresslevel=1,mtime=0)
