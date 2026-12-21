"""Appended to the UOS inventory by the Windows builder. Python 3.7, root via sudo."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import shutil
import stat
import subprocess
import tempfile
import uuid


def need(ok,reason):
    if not ok:
        raise SystemExit(reason)


def encode(raw):
    return base64.b64encode(raw).decode('ascii')


def vendor_files():
    assets={}
    for dest,(digest,choices) in requested.items():
        for name in choices:
            path=Path('/'+name).resolve()
            if (path.is_file() and path.stat().st_size<=4194304 and
                    not any(p.stat().st_uid or p.stat().st_mode&0o022 for p in (path,*path.parents))):
                content=path.read_bytes()
                if hashlib.sha256(content).hexdigest()==digest:
                    assets[dest]=encode(content)
                    break
    return assets


def identity(n):
    return str(uuid.UUID(subprocess.check_output(
        ['/sbin/blkid','-p','-o','value','-s','UUID','/dev/sdd'+str(n)]).decode().strip()))


def inspect():
    need(os.getuid()==0 and report()['status']=='sample_match_only','factory preflight failed')
    boot=Path('/boot')
    need(Path('/usr/bin/grub-script-check').is_file() and
         (boot/'grub').stat().st_dev==boot.stat().st_dev,'GRUB tools or boot volume')
    need(Path('/sys/class/block/sdd3/dev').read_text().strip()==
         '%d:%d'%(os.major(os.stat('/').st_dev),os.minor(os.stat('/').st_dev)),'unexpected disk')
    need(any(f.read_text().strip()=='1' for f in Path('/sys/class/power_supply').glob('*/online')),
         'AC power required')
    for path in (boot,boot/'grub',Path('/data/root')):
        st=path.lstat()
        need(path.resolve()==path and stat.S_ISDIR(st.st_mode) and st.st_uid==0
             and not st.st_mode&0o022,'unsafe destination')
    need(stat.S_IMODE(os.stat('/data/root').st_mode)==0o700 and
         os.stat('/data/root').st_dev==os.stat('/data').st_dev and
         not os.path.lexists('/data/root/.kirin-factory22') and
         not any(boot.glob('kirin-*')) and not os.path.lexists('/boot/grub/custom.cfg'),'existing install')
    need(shutil.disk_usage('/data').free>68<<30 and shutil.disk_usage('/boot').free>300<<20,'free space')
    disk = Path('/sys/class/block/sdd')
    size = int((disk/'size').read_text()) * 512
    parts = [[int((disk.with_name('sdd'+str(i))/key).read_text()) for key in ('start','size')]
             for i in range(1,8)]
    need(compatible(parts,size),'unsupported disk')
    for i,kind in enumerate(('vfat','ext4','ext4','ext4','ext4','ext4','swap'),1):
        need(subprocess.check_output(['/sbin/blkid','-p','-o','value','-s','TYPE',
                                      '/dev/sdd'+str(i)]).strip()==kind.encode(),'partition role')
    model = Path('/sys/class/dmi/id/product_name')
    known = model.is_file() and model.read_text().strip()=='HUAWEI QingYun L420 KLVV-W5821D'
    with open('/dev/sdd','rb',buffering=0) as f:
        head=f.read(24576)
        f.seek(size-20480)
        raw=head+f.read(20480)
    assets=vendor_files() if requested else {}
    need(set(assets)==set(requested),'unmatched vendor file')
    return dict(size=size,parts=parts,known_model=known,table=encode(raw),boot=identity(2),root=identity(3),data=identity(5),swap=identity(7),
                anchor=os.stat('/data/root').st_ino,assets=assets)


def stage():
    state=inspect()
    need(hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()==binding,'target changed')
    for filename,sha in stock.items():
        path=Path(filename)
        need(path.resolve()==path and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==sha,
             'boot files changed')
    os.umask(0o077)
    private=Path('/data/root/.kirin-factory22')
    private.mkdir(mode=0o700)
    for name,length,sha in items:
        need(name in ('jammy.squashfs','kirin-factory-ram.gz','kirin-factory-root.gz',
                      'kirin-factory-base.gz','grub/custom.cfg'),'destination')
        dest=private/name if name=='jammy.squashfs' else Path('/boot')/name
        fd,tmp=tempfile.mkstemp(dir=str(dest.parent),prefix='.factory-')
        try:
            with os.fdopen(fd,'wb') as out:
                left=length
                while left:
                    buf=sys.stdin.buffer.read(min(left,4<<20))
                    need(buf,'short transfer')
                    left-=out.write(buf)
                out.flush()
                os.fsync(out.fileno())
            h=hashlib.sha256()
            with open(tmp,'rb') as src:
                for block in iter(lambda:src.read(4<<20),b''):
                    h.update(block)
            need(h.hexdigest()==sha,'transfer digest')
            if name=='grub/custom.cfg':
                need(not sys.stdin.buffer.read(1),'unexpected extra input')
                subprocess.run(['/usr/bin/grub-script-check',tmp],check=True,stdout=subprocess.DEVNULL)
            os.link(tmp,str(dest))
            need(os.path.samefile(tmp,str(dest)) and dest.stat().st_size==length,'destination readback')
            os.sync()
        finally:
            os.unlink(tmp)
    os.sync()
    print('KIRIN-STAGED')
