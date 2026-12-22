"""Fixed UOS-side staging scope. Windows embeds pinned metadata, never shell arguments."""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess as sp
import sys
import tempfile


def need(ok,label):
    if not ok:
        raise ValueError(label)


def digest(path):
    need(path.resolve()==path and path.is_file() and path.stat().st_uid==0 and
         not path.stat().st_mode&0o022, 'unsafe file '+str(path))
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(4<<20),b''):
            h.update(chunk)
    return h.hexdigest()


boot=Path('/boot')
menu=boot/'grub/custom.cfg'
layer=boot/'kirin-test22.gz'
data=Path('/data/root')
test=data/'.kirin-test22'
image=data/'.kirin-jammy-ram/jammy.squashfs'


def validate(active):
    need(os.getuid()==0 and os.uname().release=='5.4.96-arm64-desktop','UOS')
    for parent,n in [('/',3),('/boot',2),('/data',5)]:
        found=sp.check_output(['findmnt','-nro','SOURCE,FSTYPE','-M',parent]).decode().strip()
        need(found=='/dev/sdd%d ext4'%n,'mount '+parent)
    with open('/dev/sdd','rb',buffering=0) as f:
        raw=f.read(24576)
        f.seek(510740398080-20480)
        need(hashlib.sha256(raw+f.read(20480)).hexdigest()==spec['table'],'layout changed')
    for p in [boot,menu.parent,data,image.parent]:
        need(p.resolve()==p and p.is_dir() and p.stat().st_uid==0 and not p.stat().st_mode&0o022,'parent')
    need(data.stat().st_ino==spec['anchor'] and menu.stat().st_nlink==1 and
         stat.S_IMODE(menu.stat().st_mode)==0o600 and menu.stat().st_gid==0,'anchor or mode')
    for path,sha in spec['files'].items():
        need(digest(Path(path))==sha,'changed file '+path)
    need(digest(menu)==spec['after' if active else 'before'],'menu changed')
    if active:
        need(digest(layer)==spec['layer'] and layer.stat().st_nlink==1,'layer changed')
    else:
        need(not os.path.lexists(layer),'existing layer')
    if action!='detach':
        need(not os.path.lexists(test) and shutil.disk_usage('/data').free>20<<30 and
             shutil.disk_usage('/boot').free>250<<20,'space or existing test')
        need(image.stat().st_size==spec['size'] and digest(image)==spec['media'],'source')
    if action in ('stage','detach'):
        need(Path('/sys/class/power_supply/Mains/online').read_text().strip()=='1','AC power')


def write(path,raw,sha):
    fd,tmp=tempfile.mkstemp(dir=str(path.parent),prefix='.test22-')
    tmp=Path(tmp)
    try:
        with os.fdopen(fd,'wb') as out:
            need(out.write(raw)==len(raw),'short write')
            out.flush()
            os.fsync(out.fileno())
        need(digest(tmp)==sha,'readback failed')
        if path==menu:
            need(digest(menu)==spec['before' if action=='stage' else 'after'] and
                 digest(layer)==spec['layer'],'entry changed')
            os.replace(str(tmp),str(menu))
        else:
            need(path==layer and action=='stage','unexpected path')
            os.link(str(tmp),str(layer))
    finally:
        if tmp.exists():
            tmp.unlink()
    os.sync()
    need(digest(path)==sha,'final readback failed')


def main():
    need(action in ('inspect','stage','verify','detach'),'mode')
    validate(action in ('verify','detach'))
    before,after=spec['original'],spec['original']+spec['extra']
    need(after.count(b'menuentry ')==4 and after.count(b' kirin_test22')==1 and
         after.count(b' noresume ')==4 and b'set default' not in after and
         hashlib.sha256(before).hexdigest()==spec['before'] and
         hashlib.sha256(after).hexdigest()==spec['after'],'menu bytes')
    for raw in (before,after):
        sp.run(['/usr/bin/grub-script-check'],input=raw,stdout=sp.DEVNULL,check=True,timeout=20)
    if action=='stage':
        blob=sys.stdin.buffer.read(spec['length']+1)
        need(len(blob)==spec['length'] and hashlib.sha256(blob).hexdigest()==spec['layer'],'transfer')
        write(layer,blob,spec['layer'])
        write(menu,after,spec['after'])
        validate(True)
    if action=='detach':
        write(menu,before,spec['before'])
        need(digest(layer)==spec['layer'] and layer.stat().st_nlink==1,'layer')
        layer.unlink()
        os.sync()
        validate(False)
    print('TEST22-'+action.upper()+'-OK')


try:
    main()
except Exception as exc:
    print('STOP '+(str(exc) if type(exc)==ValueError else type(exc).__name__))
