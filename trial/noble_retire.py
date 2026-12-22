"""Remove only the two identified experimental payloads, never resize a live image."""
import time
from collections import Counter


TARGET = {'system':'.noble-desktop-v1','home':'.kirin-noble-source'}


def record(label,value):
    need(label=='bitmap' and value[1] <= 1710424,'unexpected bitmap')


def note(label,*fields):
    print('NOBLE',label,*fields,flush=True)


def fingerprint(path):
    h=hashlib.sha256()
    with path.open('rb',buffering=0) as source:
        while data:=source.read(4<<20):
            h.update(data)
    return h.hexdigest()


def fscheck(path,kind,old):
    result=cmd('e2fsck','-fn',str(path),seconds=180)
    lines=result.splitlines()
    extra=[line for line in lines if line and not line.startswith(b'Pass ')
           and not re.search(rb'\d+/\d+ files .* \d+/\d+ blocks$',line)]
    allowed=[b'Free blocks count wrong (7763868, counted=6678184).',b'Fix? no',
             b'Free inodes count wrong (2043405, counted=1927376).',b'Fix? no']
    need(b'Pass 5' in result and extra==(allowed if old and kind=='system' else []),
         'unexpected read-only filesystem report')


@contextlib.contextmanager
def image_root(path,write):
    """One new loop mapping. Never adopt a prior mapping or run anything from the volume."""
    need(not cmd('losetup','-j',str(path)) and path.resolve()==path and path.is_file(),'image busy')
    with tempfile.TemporaryDirectory(dir='/run') as t:
        args=[] if write else ['--read-only']
        loop=cmd('losetup','--find','--show',*args,str(path)).strip().decode('ascii')
        need(re.fullmatch('/dev/loop[0-9]+',loop),'loop device')
        sysnode=Path('/sys/class/block')/Path(loop).name
        back=sysnode/'loop/backing_file'
        try:
            need(back.read_text().strip()==str(path)
                 and int((sysnode/'ro').read_text())==int(not write)
                 and int((sysnode/'size').read_text())*512==path.stat().st_size,'loop binding')
            flags='nosuid,nodev,noexec,noatime,'+('rw,nodiscard,errors=remount-ro' if write else 'ro,noload')
            cmd('mount','-in','-t','ext4','-o',flags,loop,t)
            try:
                root=Path(t)
                need(root.is_mount() and root.stat().st_dev==Path(loop).stat().st_rdev
                     and bool(os.statvfs(root).f_flag & os.ST_RDONLY)!=write,'image view')
                yield root
            finally:
                cmd('umount','-n',t,seconds=180)
        finally:
            if back.exists() and back.read_text().strip()==str(path):
                cmd('losetup','-d',loop)
            for _ in range(50):
                if not back.exists(): break
                time.sleep(.1)
            need(not back.exists() and not cmd('losetup','-j',str(path)),'busy after unmount')


def ensure_file(p,root):
    s=p.lstat()
    need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_dev==root.stat().st_dev
         and s.st_size<=4096 and s.st_uid==0,'marker type')
    return p.read_bytes().strip()


def protected(root,kind,fid):
    need(root.is_mount() and root.resolve()==root,'private mount')
    if kind=='system':
        base=root/'.workstation-v1'
        need(ensure_file(root/'etc/kirin/system-id',root)==fid.encode()
             and ensure_file(base/'etc/kirin/system-id',root)==fid.encode()
             and ensure_file(base/'etc/kirin/workstation-copy',root)==b'1'
             and (base/'etc/kirin/workstation-v1').is_file()
             and (base/'usr/bin/gnome-shell').is_file(),'active GNOME identity')
    else:
        need(root.stat().st_uid==1000,'personal volume')


def walk(root,skip=None):
    dev=root.stat().st_dev
    def descend(p):
        s=p.lstat()
        need(s.st_dev==dev,'crossed volume')
        if stat.S_ISDIR(s.st_mode):
            need(not p.is_mount(),'nested mount')
            for q in sorted(p.iterdir()):
                yield from descend(q)
        yield p,s
    for p in sorted(root.iterdir()):
        if p.name!=skip:
            yield from descend(p)


def preserved(root,kind,trace=None):
    """Compare all retained paths, contents, owners, modes, timestamps, links and xattrs privately."""
    h=hashlib.sha256()
    count=0
    for p,s in walk(root,TARGET[kind]):
        need(count < 90000,'unexpected retained tree')
        if stat.S_ISREG(s.st_mode):
            content=fingerprint(p)
        elif stat.S_ISLNK(s.st_mode):
            content=os.readlink(p)
            need(not set(Path(content).parts).intersection(TARGET.values()),'retained link to experimental files')
        else:
            content=s.st_rdev
        attrs=[(k,os.getxattr(p,k,follow_symlinks=False)) for k in sorted(os.listxattr(p,follow_symlinks=False))]
        row=(str(p.relative_to(root)),s.st_uid,s.st_gid,s.st_mode,s.st_mtime_ns,s.st_nlink,content,attrs)
        if trace is not None:
            trace[row[0]]=row[1:]
        h.update(repr(row).encode('utf8','surrogateescape')+b'\0')
        count+=1
    return [count,h.hexdigest()]


def scope(root,kind,fid,layers):
    protected(root,kind,fid)
    parent=root/TARGET[kind]
    s=parent.lstat()
    need(parent.resolve()==parent and stat.S_ISDIR(s.st_mode) and s.st_dev==root.stat().st_dev
         and not parent.is_mount() and parent.parent==root,'target boundary')
    if kind=='system':
        need(s.st_uid==0 and not s.st_mode & 0o022
             and ensure_file(parent/'etc/kirin/installed',root)==fid.encode()
             and not os.path.lexists(root/'.noble-desktop-v1.new'),'inactive desktop')
    else:
        need(s.st_uid==1000 and stat.S_IMODE(s.st_mode)==0o700
             and set(layers)=={'minimal.squashfs','minimal.zh.squashfs'}
             and {p.name for p in parent.iterdir()}==set(layers),'installer list')
        for name,(size,sha) in layers.items():
            p=parent/name
            info=p.lstat()
            need(p.resolve()==p and stat.S_ISREG(info.st_mode) and info.st_uid==1000
                 and info.st_nlink==1 and info.st_size==size and fingerprint(p)==sha,'installer hash')
    entries=[]
    counts=Counter()
    nodes={}
    for p,st in walk(parent):
        need(len(entries)<150000,'target growth')
        entries.append((p,st.st_ino,st.st_mode))
        if not stat.S_ISDIR(st.st_mode):
            counts[st.st_ino]+=1
        nodes[st.st_ino]=st
    need(all(nodes[i].st_nlink==k for i,k in counts.items()),'outside hard link')
    if kind=='system':
        need(len(nodes)+1==116029 and
             (s.st_blocks+sum(x.st_blocks for x in nodes.values()))*512==4446961664,'desktop footprint')
    else:
        need(len(entries)==2,'installer count')
    return parent,entries


def clear(root,kind,fid,layers):
    parent,entries=scope(root,kind,fid,layers)
    need(parent==root/TARGET[kind] and root.is_mount()
         and not os.statvfs(root).f_flag & os.ST_RDONLY,'write boundary')
    for p,ino,mode in entries:
        s=p.lstat()
        need(s.st_ino==ino and s.st_mode==mode and parent in p.parents,'content changed')
        if stat.S_ISDIR(mode):
            p.rmdir()
        else:
            p.unlink()
    parent.rmdir()
    fd=os.open(root,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)
    need(not os.path.lexists(parent),'residue')


def preflight(path,kind,layers):
    fscheck(path,kind,True)
    _,fid=header(path)
    with image_root(path,False) as root:
        scope(root,kind,fid,layers)
        saved=preserved(root,kind)
    need(saved[0]>100,'retained set')
    note(kind,'preflight passed, retained paths',saved[0])
    return saved


def directory_times_only(prior,now):
    if prior.keys()!=now.keys():
        return False
    changed=[k for k in prior if prior[k]!=now[k]]
    return bool(changed) and all(stat.S_ISDIR(prior[k][2]) and prior[k][:3]==now[k][:3]
                                 and prior[k][4:]==now[k][4:] for k in changed)


def audit(path,kind,fid,saved,prior=None):
    fscheck(path,kind,False)
    info,ident=header(path)
    need(fid==ident and info['blocks']*4096==path.stat().st_size,'volume after cleanup')
    with image_root(path,False) as root:
        protected(root,kind,fid)
        now={}
        need(not os.path.lexists(root/TARGET[kind]),'residue')
        actual=preserved(root,kind,now)
        if actual!=saved:
            # resize2fs rewrites directories when renumbering their entries. Only the
            # post-resize audit of the RAM trial allows directory mtime differences.
            ram_only(path.parent,path)
            need(prior is not None and directory_times_only(prior,now),'retained files')
            note(kind,'resized RAM only, changed directory mtimes',sum(prior[k]!=now[k] for k in prior))
    note(kind,'verified, blocks free reserved nodes',info['blocks'],info['free'],
         info['reserved'],info['used_inodes'])
    return info


def clean(path,kind,layers,saved):
    before,fid=header(path)
    need(Path('/sys/class/power_supply/Mains/online').read_text().strip()=='1','mains')
    with image_root(path,True) as root:
        protected(root,kind,fid)
        clear(root,kind,fid,layers)
    info=audit(path,kind,fid,saved)
    need(before['blocks']==info['blocks'],'image length changed')


def minimum(d):
    ram_only(d,d/'trial')
    line=cmd('resize2fs','-P','trial',cwd=d)
    need(b'Estimated minimum size' in line,'estimate')
    return int(line.split()[-1])


def shrink(d,kind,saved,test_size):
    """Only shrink a separate scratch filesystem. Never resize the enrolled images."""
    path=d/'trial'
    ram_only(d,path)
    _,fid=header(path)
    prior={}
    with image_root(path,False) as root:
        need(preserved(root,kind,prior)==saved,'copy contents before shrink')
    for _ in range(6):
        ram_only(d,path)
        cmd('e2fsck','-fp','trial',cwd=d)
        before=header(path)[0]['blocks']
        lower=minimum(d)
        if test_size:
            target=(6 if kind=='system' else 2)<<18
            if lower>target:
                target=((lower+262143)//262144+1)<<18
            need(target<before,'candidate')
            cmd('resize2fs','trial',str(target),cwd=d)
        elif lower<before:
            cmd('resize2fs','-M','trial',cwd=d)
        else:
            break
        fscheck(path,kind,False)
        if test_size or header(path)[0]['blocks']==before:
            break
    info=audit(path,kind,fid,saved,prior)
    note(kind,'trial blocks and next estimate',info['blocks'],minimum(d))
    if not test_size:
        with subprocess.Popen(['zstd','-q','-3','-T2','-c','trial'],cwd=d,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
            size=0
            while buf:=proc.stdout.read(1<<20):
                size+=len(buf)
            need(proc.wait(timeout=15)==0 and size>0,'compression')
            note(kind,'compressed bytes',size)


@contextlib.contextmanager
def live_image(kind,proof,row):
    """Private full Data view. Existing Shared and UOS Home bindings stay as they were."""
    with tempfile.TemporaryDirectory(dir='/run') as t:
        cmd('mount','-in','-t','ext4','-o','rw,errors=remount-ro,nosuid,nodev,noexec,noatime','/dev/sdd5',t)
        try:
            mount=Path(t)
            folder=mount/'root/.kirin-ubuntu-v1'
            need(mount.is_mount() and mount.stat().st_dev==Path('/dev/sdd5').stat().st_rdev
                 and folder.resolve()==folder and folder.stat().st_uid==0
                 and stat.S_IMODE(folder.stat().st_mode)==0o700 and folder.stat().st_dev==mount.stat().st_dev,
                 'Data target')
            path=inspect(folder,kind,proof)
            need(list(stamp(path))==row['stamp'] and path.name==kind+'.img','unexpected source')
            yield path
            check=inspect(folder,kind,proof)
            need(stamp(check)[:3]==tuple(row['stamp'][:3]) and
                 Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','image identity')
        finally:
            cmd('umount','-n',t)


def views():
    num=Path('/sys/class/block/sdd5/dev').read_text().strip()
    pairs=[]
    for who in ('1','self'):
        lines=Path('/proc',who,'mountinfo').read_text().splitlines()
        state=sorted(row.split()[3:6] for row in lines if row.split()[2]==num)
        need(len(state)==2 and {a[1] for a in state}=={'/mnt/Shared','/mnt/UOS-Home'},'Data mounts')
        pairs.append(state)
    need(pairs[0]==pairs[1],'unexpected private mounts')
    return pairs[0]


def run(mode,proof,rows,layers,saved):
    try:
        need(mode in ('inspect','rehearse','retire','audit') and list(rows)==['system','home'],'mode')
        guard()
        before_views=views()
        session=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        if mode=='inspect':
            with view() as folder:
                for kind in rows:
                    path=inspect(folder,kind,proof)
                    before=stamp(path)
                    preflight(path,kind,layers)
                    need(stamp(path)==before,'source changed')
        elif mode=='rehearse':
            observed={'session':session}
            for kind,row in rows.items():
                with scratch() as d:
                    need(make_copy(d,kind,proof)==row['stamp'],'image changed')
                    path=d/'trial'
                    need(fingerprint(path)==row['digest'],'rollback bytes')
                    observed[kind]=preflight(path,kind,layers)
                    ram_only(d,path)
                    clean(path,kind,layers,observed[kind])
                    shrink(d,kind,observed[kind],True)
            print('RESULT '+json.dumps(observed),flush=True)
        elif mode=='retire':
            need(saved['session']==session,'different session')
            with view() as folder:
                for kind,row in rows.items():
                    path=inspect(folder,kind,proof)
                    need(list(stamp(path))==row['stamp'] and preflight(path,kind,layers)==saved[kind],
                         'changed since rehearsal')
            for kind,row in rows.items():
                with live_image(kind,proof,row) as path:
                    clean(path,kind,layers,saved[kind])
                note(kind,'cleaned and read back')
        else:
            for kind in rows:
                with view() as folder:
                    path=inspect(folder,kind,proof)
                    before=stamp(path)
                    audit(path,kind,header(path)[1],saved[kind])
                with scratch() as d:
                    need(make_copy(d,kind,proof)==list(before),'audit source')
                    shrink(d,kind,saved[kind],False)
                with view() as folder:
                    need(stamp(inspect(folder,kind,proof))==before,'audit changed')
        # kuos checks the original desktop namespace in guard(). Compare both views after isolation.
        need(views()==before_views and Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0',
             'unexpected storage change')
        note(mode,'passed')
    except BaseException as e:
        label=str(e) if type(e)==ValueError else type(e).__name__
        note('stopped',label,[f.lineno for f in traceback.extract_tb(e.__traceback__)][-6:])
        raise SystemExit(1)
