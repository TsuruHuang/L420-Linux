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
