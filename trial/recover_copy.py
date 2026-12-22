"""Recover only a fresh clone of an unmounted Ubuntu image with an outstanding journal."""
import errno
import struct


def copy_extents(src,dst,size):
    # Data and holes are discovered by the host filesystem, not by parsing guest ext4.
    os.ftruncate(dst,size)
    pos=0
    total=0
    while pos<size:
        try:
            pos=os.lseek(src,pos,os.SEEK_DATA)
        except OSError as e:
            if e.errno==errno.ENXIO:
                break
            raise
        end=min(os.lseek(src,pos,os.SEEK_HOLE),size)
        require(pos<end,'bad extent')
        while pos<end:
            data=os.pread(src,min(1024**2,end-pos),pos)
            require(data and os.pwrite(dst,data,pos)==len(data),'short copy')
            require(data==os.pread(dst,len(data),pos),'copy mismatch')
            pos+=len(data)
            total+=len(data)
    require(total>0,'empty source')
    os.fsync(dst)


def journal(path):
    with path.open('rb') as f:
        f.seek(1024)
        sb=f.read(1024)
    require(sb[56:58]==b'\x53\xef' and struct.unpack_from('<H',sb,58)[0] in (0,1),'superblock')
    return bool(struct.unpack_from('<I',sb,96)[0]&4)


def recover(cfg,which,mode):
    require(which in ('home','system') and mode in ('clone','activate'),'mode')
    require(inspect()=={k:v for k,v in cfg.items() if k not in ('home','system','system_size')},'layout')
    require(FOLDER.resolve()==FOLDER and FOLDER.stat().st_uid==0 and
            stat.S_IMODE(FOLDER.stat().st_mode)==0o700,'folder')
    require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'ac')
    src=FOLDER/(which+'.img')
    dst=FOLDER/(which+'.recovered-04')
    require(not os.statvfs(str(DATA)).f_flag & os.ST_RDONLY,'read only')
    if cfg['disk']=='sdd':
        require(Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','data errors')
    size=cfg['size' if which=='home' else 'system_size']

    def validate(p):
        st=p.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==0 and st.st_nlink==1 and
                st.st_dev==DATA.stat().st_dev and stat.S_IMODE(st.st_mode)==0o600 and
                st.st_size==size and fsid(p)==cfg[which],'file')
        require(not tool('/sbin/losetup','-j',str(p)),'in use')
        return st

    old=validate(src)
    require(journal(src),'no pending journal')
    os.umask(0o077)
    if mode=='clone':
        fs=os.statvfs(str(DATA))
        require(fs.f_bavail*fs.f_frsize>size+32*1024**3,'space')
        with src.open('rb') as f,dst.open('x+b') as out:
            copy_extents(f.fileno(),out.fileno(),size)
        validate(dst)
        require(journal(dst),'clone')
        tool('/sbin/e2fsck','-p','-E','journal_only',str(dst))
        with dst.open('r+b') as f:
            os.posix_fallocate(f.fileno(),0,size)
            os.fsync(f.fileno())
    new=validate(dst)
    require(not journal(dst) and new.st_blocks*512>=size,'clone not clean')
    tool('/sbin/e2fsck','-fn',str(dst))
    require(os.path.samestat(old,src.lstat()) and os.path.samestat(new,dst.lstat())
            and old.st_mtime_ns==src.stat().st_mtime_ns,'changed')
    if mode=='activate':
        backup=FOLDER/(which+'.before-recovery-04')
        os.link(str(src),str(backup))
        syncdir()
        os.replace(str(dst),str(src))
        syncdir()
        require(os.path.samestat(old,backup.stat()) and os.path.samestat(new,validate(src)),'switch')
    syncdir()
    print('KIRIN-RECOVERY-OK',which,mode)


def syncdir():
    fd=os.open(str(FOLDER),os.O_RDONLY|os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


if __name__=='__main__':
    try:
        recover(json.loads(sys.argv[1]),sys.argv[2],sys.argv[3])
    except Exception as e:
        import traceback
        print('KIRIN-RECOVERY-ERROR',type(e).__name__,traceback.extract_tb(sys.exc_info()[2])[-1].lineno,
              getattr(e,'returncode',0),getattr(e,'errno',0))
