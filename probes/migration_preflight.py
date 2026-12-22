"""Independent maintenance session checks. No activation or disk writes."""
import base64
import contextlib
import fcntl
import tempfile
import time

disk_name = '/dev/sdd'
disk_node = Path('/sys/class/block/sdd')
old = expected['parts']
new = plan['parts']
ids = plan['ids']
old_shared = dict(expected['shared'],inode=ids['shared_inode'])
new_shared = dict(old_shared,parts=new,table=plan['new_hash'])
current = 'checking'
assets = {k:base64.b64decode(v,validate=True) for k,v in plan['assets'].items()}


def ensure(condition, reason):
    if not condition:
        raise ValueError(reason)


def note(name):
    global current
    current = name
    print('KIRIN',name,flush=True)


def data_hash(raw):
    return hashlib.sha256(raw).hexdigest()


def file_hash(p):
    ensure(p.is_file() and p.resolve()==p,'file type')
    h=hashlib.sha256()
    with p.open('rb') as f:
        while buf:=f.read(4<<20):
            h.update(buf)
    return h.hexdigest()


def table_bytes():
    with open(disk_name,'rb',buffering=0) as d:
        h=d.read(6*4096)
        d.seek(-5*4096,2)
        return h+d.read(5*4096)


def power():
    ensure(any(f.read_text().strip()=='1' for f in Path('/sys/class/power_supply').glob('*/online'))
           and any(int(f.read_text())>=65 for f in Path('/sys/class/power_supply').glob('*/capacity')),
           'power')
    ensure(Path('/proc/sys/kernel/random/boot_id').read_text().strip()==plan['session'],'RAM session')
    ensure(len(Path('/proc/swaps').read_text().splitlines())==1
           and Path('/sys/power/resume').read_text().strip()=='0:0','resume active')


def detached(layout):
    power()
    _idle(layout)
    ensure(data_hash(table_bytes())==(expected['table'] if layout==old else plan['new_hash']),'GPT state')


def fs_check(n,blocks):
    ensure(n in (2,3,4,5,6,8),'filesystem')
    dev=disk_name+str(n)
    with open(dev,'rb',buffering=0) as f:
        _ext4(f.read(4096),ids[str(n)],blocks*8)
    _run('e2fsck','-fn',dev,timeout=3600)


@contextlib.contextmanager
def mounted(n,writable=False):
    ensure(n in (1,2,3,5,6,8) and (not writable or n in (2,8)),'mount scope')
    dev=disk_name+str(n)
    target=work/('p'+str(n))
    target.mkdir(mode=0o700)
    try:
        kind='ext4' if n!=1 else 'vfat'
        opts='rw,errors=remount-ro' if writable else ('ro,noload' if n!=1 else 'ro')
        _run('mount','-n','-i','-t',kind,'-o',opts+',noexec,nosuid,nodev,noatime',dev,str(target))
        try:
            ensure(target.is_mount() and target.stat().st_dev==Path(dev).stat().st_rdev
                   and bool(os.statvfs(target).f_flag & os.ST_RDONLY)!=writable,'wrong mount')
            yield target
        finally:
            _run('umount','-n',str(target),timeout=300)
    finally:
        target.rmdir()


def verify_boot(which):
    with mounted(2) as boot, mounted(1) as efi:
        for key,digest in plan['stock'].items():
            p=(efi/Path(key).relative_to('/boot/efi') if key.startswith('/boot/efi/')
               else boot/Path(key).relative_to('/boot'))
            ensure(file_hash(p)==digest,'factory files')
        for key,digest in expected['boot'].items():
            if key!='/grub/custom.cfg':
                ensure(file_hash(boot/key.lstrip('/'))==digest,'prior boot files')
        ensure(file_hash(boot/'grub/custom.cfg')==data_hash(assets[which]),'menu')
        for name,payload in assets.items():
            if not name.endswith('.gz'):continue
            p=boot/name
            if which!='before' or os.path.lexists(p):
                ensure(file_hash(p)==data_hash(payload),'new boot file')
        ensure(os.statvfs(boot).f_bavail*os.statvfs(boot).f_frsize>16<<20,'boot space')


def syntax():
    with mounted(3) as root:
        tool=root/'usr/bin/grub-script-check'
        ensure(tool.resolve()==tool and tool.is_file() and tool.stat().st_uid==0
               and not tool.stat().st_mode&0o022 and tool.stat().st_size<16<<20,'checker')
        with tempfile.TemporaryDirectory(dir='/usr/local/lib',prefix='migration-') as d:
            checker=Path(d)/'grub-check'
            ensure(checker.resolve()==checker and _run('findmnt','-nro','FSTYPE','-T',d).strip()
                   in (b'overlay',b'tmpfs'),'RAM checker')
            with checker.open('xb') as out:
                out.write(tool.read_bytes())
                os.fchmod(out.fileno(),0o700)
            ensure(file_hash(checker)==file_hash(tool),'grub parser')
            for tag,count in (('before',4),('interim',5),('final',4)):
                raw=assets[tag]
                ensure(len(raw)<8192 and raw.count(b'menuentry ')==raw.count(b' noresume ')==count
                       and b'resume=' not in raw,'menu shape')
                p=subprocess.run([str(checker)],input=raw,capture_output=True,timeout=30)
                ensure(p.returncode==0,'GRUB syntax')


def verify_payload():
    with mounted(6) as root:
        d=root/'backup'
        ensure(d.resolve()==d and d.is_dir(),'recovery directory')
        for tag in ('system','boot'):
            p=d/(tag+'.dim')
            md=d/(tag+'.md5')
            ensure(p.resolve()==p and md.resolve()==md and p.is_file() and md.is_file()
                   and md.stat().st_size<512,'factory data')
            fields=md.read_bytes().split()
            ensure(len(fields)==2 and fields[1].lstrip(b'*')==p.name.encode(),'factory name')
            h=hashlib.md5()
            with p.open('rb') as src:
                while block:=src.read(4<<20):h.update(block)
            ensure(h.hexdigest().encode()==fields[0].lower(),'factory readback')


def capacity(n,root):
    fs=os.statvfs(root)
    print('KIRIN capacity slot',n,'MiB used',(fs.f_blocks-fs.f_bfree)*fs.f_frsize>>20,
          'available',fs.f_bavail*fs.f_frsize>>20,flush=True)


def retained():
    with mounted(5) as root:
        capacity(5,root)
        home=root/'root'
        ensure(home.resolve()==home and home.stat().st_ino==old_shared['anchor'],'anchor')
        shared=root/'Shared'
        ensure(shared.resolve()==shared and shared.is_dir() and shared.stat().st_ino==old_shared['inode']
               and shared.stat().st_uid==shared.stat().st_gid==1000,'Shared')
        for name in ('system','home'):
            p=home/'.kirin-ubuntu-v1'/(name+'.img')
            ensure(p.resolve()==p and p.is_file() and p.stat().st_nlink==1 and
                   p.stat().st_blocks*512>=p.stat().st_size,'retained 24.04')
            _run('e2fsck','-fn',str(p),timeout=1200)
        ensure((home/'.kirin-jammy-ram/jammy.squashfs').is_file() and
               (home/'.kirin-jammy-home-v1/ubuntu').is_dir(),'Daily')


def independent(state):
    with mounted(8) as root:
        capacity(8,root)
        cfg=root/'etc/kirin/shared.json'
        ensure(cfg.resolve()==cfg and cfg.is_file() and cfg.stat().st_uid==0 and cfg.stat().st_nlink==1
               and stat.S_IMODE(cfg.stat().st_mode)==0o600 and json.loads(cfg.read_bytes())==state,'Shared config')
        ensure((root/'etc/kirin/partition-v1').read_bytes()==b'jammy-independent-1\n' and
               (root/'home/ubuntu').stat().st_uid==1000 and (root/'usr/lib/systemd/systemd').is_file()
               and not os.access(root/'usr/sbin/wpa_supplicant',os.X_OK),'Independent')


def inspect():
    note('verify maintenance and power')
    power()
    preflight()
    detached(old)
    ensure(_run('findmnt','-nro','PROPAGATION','-M','/').strip()==b'private' and
           _run('findmnt','-nro','FSTYPE','-T',str(work)).strip()==b'tmpfs','mount isolation')
    ensure(moves(old,new) and data_hash(assets['target'])==plan['new_hash'],'planned move')
    ensure(len(assets['target'])==45056 and len(assets['swap'])==4096,'metadata')
    with open('/dev/sdd7','rb',buffering=0) as f:
        ensure(f.read(4096)==assets['swap'],'swap header')
    swapped_header(assets['swap'],old[6][1]*512,new[6][1]*512)
    note('verify boot and factory syntax')
    verify_boot('before')
    syntax()
    note('verify factory image checksums before migration')
    verify_payload()
    note('verify Shared Daily and both existing images')
    retained()
    independent(old_shared)
    note('check unmounted filesystems')
    for n in (2,3,4,5,6,8):
        fs_check(n,old[n-1][1]//8)
        if n in (4,6,8):
            ensure(ids['minimum'+str(n)]<new[n-1][1]//8,'below estimated minimum')
    detached(old)
    _mains()
    note('read only migration checks passed')
