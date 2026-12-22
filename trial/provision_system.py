"""Executed only after the fixed UOS inspect() and home verification definitions."""


def system_volume(mode, cfg):
    disk = FOLDER/"system.img"
    length = 32*1024**3
    ident = str(uuid.UUID(cfg['system']))
    require(mode in ('create','verify') and cfg['system_size']==length and
            len({cfg[k] for k in ('system','data','home','swap')})==4,'settings')
    verify({k:v for k,v in cfg.items() if k not in ('system','system_size')})
    require(FOLDER.stat().st_dev==DATA.stat().st_dev and FOLDER.stat().st_gid==0,'directory')
    if mode=='create':
        space=os.statvfs(str(DATA))
        require(space.f_frsize*space.f_bavail>length+32*1024**3,'space')
        require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'power')
        os.umask(0o077)
        fd=os.open(str(disk),os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            info=os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_size==0 and info.st_nlink==1
                    and info.st_dev==DATA.stat().st_dev,'not new')
            os.posix_fallocate(fd,0,length)
            os.fsync(fd)
            require(os.path.samestat(info,disk.lstat()) and os.fstat(fd).st_blocks*512>=length,'allocation')
            tool('/sbin/mke2fs','-q','-F','-t','ext4','-b','4096','-U',ident,'-L','KirinSystem',
                 '-E','root_owner=0:0,nodiscard,lazy_itable_init=0,lazy_journal_init=0',str(disk))
            os.fsync(fd)
            require(os.path.samestat(info,disk.lstat()) and fsid(disk)==ident,'format')
            os.posix_fallocate(fd,0,length)
            os.fsync(fd)
        finally:
            os.close(fd)
        parent=os.open(str(FOLDER),os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    info=disk.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==info.st_gid==0 and info.st_nlink==1 and
            info.st_dev==DATA.stat().st_dev and stat.S_IMODE(info.st_mode)==0o600 and
            info.st_size==length and info.st_blocks*512>=length and fsid(disk)==ident,'system')
    tool('/sbin/e2fsck','-fn',str(disk))
    print('KIRIN-SYSTEM-VERIFIED',info.st_size,info.st_blocks*512)


if __name__=='__main__':
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C')
    try:
        system_volume(sys.argv[1],json.loads(sys.argv[2]))
    except Exception as error:
        import traceback
        print('KIRIN-SYSTEM-ERROR',type(error).__name__,traceback.extract_tb(sys.exc_info()[2])[-1].lineno,
              getattr(error,'returncode',0),getattr(error,'errno',0))
