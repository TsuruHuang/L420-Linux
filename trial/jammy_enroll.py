"""Continuation of provision_home.inspect. UOS only, no mounts or disk utilities that can write."""
import hashlib
import zlib

dest = ANCHOR/'.kirin-jammy-v1'
file = dest/'desktop.img'
count = 32*1024**3


def sync_dir(d):
    fd=os.open(str(d),os.O_RDONLY|os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def restore_blocks(out,blocks):
    stride=65536+4
    require(0<len(blocks)<=16*1024**2 and len(blocks)%stride==0,'payload size')
    last=-1
    for start in range(0,len(blocks),stride):
        idx=int.from_bytes(blocks[start:start+4],'big')
        require(last<idx<count//65536,'payload offset')
        out.seek(idx*65536)
        require(out.write(blocks[start+4:start+stride])==65536,'short write')
        last=idx


def verify(path,info):
    s=path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o600 and
            s.st_nlink==1 and s.st_dev==DATA.stat().st_dev and
            s.st_size==count and s.st_blocks*512>=count and fsid(path)==info['volume'],'image')
    require(not tool('/sbin/losetup','-j',str(path)),'busy')
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(4*1024**2),b''):
            h.update(b)
    require(h.hexdigest()==info['digest'],'not pristine')
    tool('/sbin/e2fsck','-fn',str(path))


def enroll():
    stream=sys.stdin.buffer
    require(stream.readline(64)==b'KIRIN-EMPTY\n','frame')
    cfg=json.loads(stream.readline(4096))
    info=cfg['blank']
    require(inspect()==cfg['layout'] and info['capacity']==count and
            str(uuid.UUID(info['volume']))==info['volume'] and info['volume'] not in cfg['protected'],'device')
    require(hashlib.sha256(Path('/boot/grub/custom.cfg').read_bytes()).hexdigest()==cfg['menu'],'menu')
    require(Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','data error')
    require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'power')
    blob=stream.read(8388609)
    require(0<len(blob)<=8388608 and hashlib.sha256(blob).hexdigest()==info['packed'],'transfer')
    os.umask(0o077)
    if not os.path.lexists(str(dest)):
        fs=os.statvfs(str(DATA))
        require(fs.f_bavail*fs.f_frsize>count+32*1024**3,'free space')
        dest.mkdir(mode=0o700)
        sync_dir(ANCHOR)
        temp=dest/'pending.img'
        fd=os.open(str(temp),os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'r+b') as out:
            os.posix_fallocate(fd,0,count)
            restore_blocks(out,zlib.decompress(blob))
            out.flush()
            os.fsync(fd)
        verify(temp,info)
        os.link(str(temp),str(file))
        temp.unlink()
        sync_dir(dest)
    else:
        s=dest.lstat()
        require(stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o700
                and s.st_dev==DATA.stat().st_dev and set(os.listdir(str(dest)))=={'desktop.img'},'existing directory')
        verify(file,info)
    require(fsid(file)==info['volume'] and file.lstat().st_nlink==1,'readback')
    print('KIRIN-EMPTY-OK')


try:
    enroll()
except Exception as exc:
    print('KIRIN-EMPTY-FAIL',str(exc)[:40] if type(exc)==ValueError else type(exc).__name__)
    sys.exit(1)
