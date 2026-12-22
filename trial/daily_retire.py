"""One enrolled retirement, preserving the Maintenance login and all other volumes."""
import contextlib
import ctypes
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import traceback
import uuid

DROP = ('kirin-daily.gz','kirin-daily8.gz','kirin-daily8-r1.gz')


def need(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def call(*args, data=None):
    return subprocess.run(args,input=data,check=True,capture_output=True,timeout=100).stdout


def digest(path):
    st=path.lstat()
    need(path.resolve()==path and stat.S_ISREG(st.st_mode) and st.st_nlink==1
         and st.st_uid==0 and not st.st_mode&0o022,'file type')
    h=hashlib.sha256()
    with path.open('rb') as f:
        while chunk:=f.read(4<<20):
            h.update(chunk)
    return h.hexdigest()


def signature(st):
    return (st.st_ino,st.st_mode,st.st_size,st.st_nlink,st.st_uid,st.st_gid,st.st_mtime_ns,st.st_ctime_ns)


def contents(home):
    st=home.lstat()
    need(home.name=='ubuntu' and home.parent.name=='.kirin-jammy-home-v1'
         and home.resolve()==home and stat.S_ISDIR(st.st_mode)
         and st.st_uid==st.st_gid==1000 and stat.S_IMODE(st.st_mode)==0o700, 'home')
    rows=[]
    def visit(folder):
        for p in sorted(folder.iterdir()):
            s=p.lstat()
            need(s.st_dev==st.st_dev and (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode)
                 or stat.S_ISLNK(s.st_mode)) and p.suffix not in ('.img','.raw','.squashfs','.qcow2'),
                 'unexpected content')
            if stat.S_ISDIR(s.st_mode):
                need(not p.is_mount(),'nested mount')
                visit(p)
            rows.append((p,signature(s)))
    visit(home)
    return rows


def clear(home,rows):
    need(rows and rows==contents(home),'changed tree')
    for p,mark in rows:
        s=p.lstat()
        need(home in p.parents and p.parent.resolve()==p.parent and s.st_dev==home.stat().st_dev,'boundary')
        if stat.S_ISDIR(s.st_mode):
            need(s.st_ino==mark[0] and s.st_mode==mark[1], 'changed directory')
            p.rmdir()
        else:
            need(signature(s)==mark, 'changed file')
            p.unlink()
    need(not any(home.iterdir()),'not empty')
    sync_dir(home)


def sync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def rewrite(boot,spec):
    path=boot/'grub/custom.cfg'
    need(digest(path)==spec['before'] and set(spec['removed'])==set(DROP),'old menu')
    prefix,independent,daily,station,maintenance=path.read_bytes().split(b'menuentry ')
    need(daily.startswith(b"'Ubuntu 22.04 Daily'") and daily.split().count(b'kirin_daily')==1,'entry')
    raw=b'menuentry '.join((prefix,independent,station,maintenance))
    need(hashlib.sha256(raw).hexdigest()==spec['after'] and raw.count(b'menuentry ')==3
         and raw.count(b' noresume ')==3 and b'kirin-daily' not in raw,'new menu')
    return raw


def publish(boot,spec):
    path=boot/'grub/custom.cfg'
    raw=rewrite(boot,spec)
    for name in DROP:
        need(digest(boot/name)==spec['removed'][name], 'attachment')
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.remove-daily-')
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),stat.S_IMODE(path.stat().st_mode))
            need(f.write(raw)==len(raw),'short menu')
            f.flush()
            os.fsync(f.fileno())
        need(Path(tmp).read_bytes()==raw and digest(path)==spec['before'],'staged menu')
        os.replace(tmp,path)
        tmp=None
        sync_dir(path.parent)
        need(digest(path)==spec['after'],'published menu')
    finally:
        if tmp is not None:
            Path(tmp).unlink()
    for name in DROP:
        p=boot/name
        need(digest(p)==spec['removed'][name] and p.parent==boot,'scope')
        p.unlink()
    sync_dir(boot)


def ready(spec):
    need(os.getuid()==0 and Path('/').stat().st_dev==Path('/dev/sdd8').stat().st_rdev
         and Path('/sys/class/power_supply/Mains/online').read_text().strip()=='1'
         and json.loads(Path('/etc/kirin/shared.json').read_bytes())==spec['shared'],'identity')
    call('/usr/local/bin/kuos','check')
    with open('/dev/sdd2','rb',buffering=0) as f:
        page=f.read(4096)
    need(page[1080:1084]==bytes.fromhex('53ef0100') and
         str(uuid.UUID(bytes=page[1128:1144]))==spec['boot_uuid'],'boot identity')
    attached={(Path('/sys/class/block')/('sdd'+n)/'dev').read_text().strip() for n in ('2','3')}
    for p in Path('/proc').glob('[0-9]*/mountinfo'):
        try:
            need(not any(x.split()[2] in attached for x in p.read_text(errors='replace').splitlines()),'busy')
        except (FileNotFoundError,ProcessLookupError):
            pass
    call('e2fsck','-fn','/dev/sdd2')


@contextlib.contextmanager
def volume(n,writable=False):
    need(n in (2,3,5) and (not writable or n in (2,5)),'mount range')
    dev='/dev/sdd'+str(n)
    unlock=n==2 and writable
    with tempfile.TemporaryDirectory(dir='/run') as temp:
        target=Path(temp)
        try:
            if unlock:
                need(Path('/sys/class/power_supply/Mains/online').read_text().strip()=='1','mains')
                call('blockdev','--setrw',dev)
            flags='nosuid,nodev,noatime,noexec,'
            flags+='rw,errors=remount-ro' if writable or n==5 else 'ro,noload'
            call('mount','-in','-t','ext4','-o',flags,dev,temp)
            try:
                if n==5 and not writable:
                    call('mount','-in','-o','remount,bind,ro,nodev,nosuid,noexec,noatime',temp)
                need(target.is_mount() and target.stat().st_dev==Path(dev).stat().st_rdev
                     and bool(os.statvfs(temp).f_flag & os.ST_RDONLY)!=writable,'mount')
                yield target
            finally:
                call('umount','-n',temp)
        finally:
            if unlock:
                call('blockdev','--setro',dev)
                need(call('blockdev','--getro',dev).strip()==b'1','protection')


def check_boot(spec,finished):
    with volume(2) as root:
        for key,h in spec['boot'].items():
            p=root/key.lstrip('/')
            if finished and p.name in DROP:
                need(not os.path.lexists(p),'residue')
            else:
                need(digest(p)==(spec['after'] if finished and key=='/grub/custom.cfg' else h),'boot file')
        raw=(root/'grub/custom.cfg').read_bytes() if finished else rewrite(root,spec)
        stock={k:digest(root/k) for k in ('grub/grub.cfg','grub/grubenv','initrd.img-5.4.96-arm64-desktop',
                                              'vmlinuz-5.4.96-arm64-desktop')}
    with volume(3) as root:
        tool=root/'usr/bin/grub-script-check'
        need(tool.resolve()==tool and tool.is_file() and tool.stat().st_uid==0
             and not tool.stat().st_mode&0o022 and tool.stat().st_size<16<<20,'checker')
        lib=Path('/usr/local/lib')
        need(lib.resolve()==lib and lib.stat().st_uid==0 and not lib.stat().st_mode&0o022,
             'checker parent')
        with tempfile.TemporaryDirectory(dir=lib) as d:
            checker=Path(d)/'grub-check'
            need(checker.resolve()==checker and call('findmnt','-nro','FSTYPE','-T',d).strip()
                 ==b'ext4' and checker.parent.stat().st_dev==Path('/').stat().st_dev,'local checker')
            with checker.open('xb') as out:
                out.write(tool.read_bytes())
                os.fchmod(out.fileno(),0o700)
            need(digest(checker)==digest(tool),'checker readback')
            subprocess.run([str(checker)],input=raw,capture_output=True,check=True,timeout=20)
    return stock


def inventory(data,spec):
    root=data/'root'
    profile=root/'.kirin-jammy-home-v1'
    home=profile/'ubuntu'
    need(root.stat().st_ino==spec['shared']['anchor'] and profile.resolve()==profile
         and profile.stat().st_uid==0 and stat.S_IMODE(profile.stat().st_mode)==0o700
         and not os.path.lexists(root/'.kirin-jammy-home-v1.new'),'profile')
    media=root/'.kirin-jammy-ram/jammy.squashfs'
    need(media.stat().st_size==spec['media_size'] and digest(media)==spec['media'],'RAM source')
    account=profile/'account'
    need(stat.S_IMODE(account.stat().st_mode)==0o600 and 40<=account.stat().st_size<=256,'account')
    keep=[signature(account.stat()),home.stat().st_ino,signature(media.stat())]
    for kind in ('system','home'):
        p=root/'.kirin-ubuntu-v1'/(kind+'.img')
        need(p.resolve()==p and p.is_file() and p.stat().st_dev==data.stat().st_dev,'24.04')
        keep.append(signature(p.stat()))
    rows=contents(home)
    marks={mark[0] for _,mark in rows}|{home.stat().st_ino}
    for pid in Path('/proc').glob('[0-9]*'):
        try:
            for fd in [pid/'cwd',*(pid/'fd').iterdir()]:
                try:
                    s=fd.stat()
                    need(not (s.st_dev==data.stat().st_dev and s.st_ino in marks),'open Daily file')
                except (FileNotFoundError,ProcessLookupError):
                    pass
        except (FileNotFoundError,ProcessLookupError):
            pass
    h=hashlib.sha256()
    for p,mark in rows:
        h.update(repr((p.relative_to(home).as_posix(),mark)).encode('utf8','surrogateescape'))
    size=sum(p.lstat().st_blocks*512 for p,_ in rows)
    need(size<600<<20,'unexpected size')
    return home,rows,dict(keep=hashlib.sha256(repr(keep).encode()).hexdigest(),tree=h.hexdigest(),
                          count=len(rows),size=size,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip())


def main(spec,mode,saved):
    os.chdir('/')
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C')
    try:
        need(mode in ('check','audit','apply'),'mode')
        ready(spec)
        need(ctypes.CDLL(None).unshare(0x20000)==0,'isolate')
        call('mount','--make-rprivate','/')
        before=check_boot(spec,mode=='audit')
        print('DAILY boot hashes and GRUB syntax passed',flush=True)
        with volume(5) as data:
            _,rows,snap=inventory(data,spec)
            print('DAILY old home entries and allocated bytes',len(rows),snap['size'],flush=True)
        if mode=='audit':
            need(not rows,'nonempty')
        else:
            need(rows and len(rows)<100000,'old home')
        if mode=='check':
            print('SNAP '+json.dumps(snap,sort_keys=True))
        if mode=='apply':
            need(saved==snap,'changed preview')
            with volume(2,True) as boot:
                publish(boot,spec)
            call('e2fsck','-fn','/dev/sdd2')
            need(check_boot(spec,True)==before,'stock mismatch')
            print('DAILY menu and boot attachments verified',flush=True)
            with volume(5,True) as data:
                home,rows,current=inventory(data,spec)
                need(current==snap,'changed tree')
                clear(home,rows)
            with volume(5) as data:
                _,remaining,final=inventory(data,spec)
                need(not remaining and final['keep']==snap['keep'],'retained content')
            print('DAILY Maintenance dependencies and 24.04 metadata intact',flush=True)
        print('DAILY '+mode+' verified',flush=True)
    except BaseException as err:
        label=str(err) if type(err)==RuntimeError else type(err).__name__
        print('DAILY stopped',label,[x.lineno for x in traceback.extract_tb(err.__traceback__)][-6:],flush=True)
        raise SystemExit(1)
