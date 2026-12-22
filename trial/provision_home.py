"""UOS-only enrollment. Create a new ordinary file; never format an existing file or device."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import uuid

DATA=Path("/data")
# Use UOS's already mounted, administrator-only bind rather than its user-owned parent.
ANCHOR=Path("/root")
FOLDER=ANCHOR/".kirin-ubuntu-v1"
IMAGE=FOLDER/"home.img"
SIZE=16*1024**3


def require(value, reason):
    if not value:
        raise ValueError(reason)


def tool(*args):
    return subprocess.run(args,check=True,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,timeout=180).stdout.decode().strip()


def fsid(name):
    return str(uuid.UUID(tool("/sbin/blkid","-p","-s","UUID","-o","value",str(name))))


def inspect():
    require(os.getuid()==0 and os.uname().release=="5.4.96-arm64-desktop","kernel")
    require(tool("findmnt","-nro","SOURCE,FSTYPE","-M","/").split()==["/dev/sdd3","ext4"],"root")
    require(tool("findmnt","-nro","SOURCE,FSTYPE","-M","/data").split()==["/dev/sdd5","ext4"],"data")
    parent=DATA.stat()
    require(DATA.resolve()==DATA and (parent.st_uid,parent.st_gid)==(1000,1000) and
            stat.S_IMODE(parent.st_mode)==0o755,"owner")
    root=ANCHOR.lstat()
    require(stat.S_ISDIR(root.st_mode) and root.st_uid==root.st_gid==0 and
            stat.S_IMODE(root.st_mode)==0o700 and root.st_dev==parent.st_dev and
            os.path.samestat(root,(DATA/"root").lstat()) and
            tool("findmnt","-nro","SOURCE,FSTYPE","-M","/root").split()==["/dev/sdd5[/root]","ext4"],"anchor")
    require(DATA.stat().st_dev==os.stat("/dev/sdd5").st_rdev,"mount")
    require(os.sysconf("SC_PAGE_SIZE")==4096,"page size")
    parts=[]
    for n in range(1,8):
        p=Path("/sys/class/block/sdd"+str(n))
        parts.append([int((p/key).read_text()) for key in ("start","size")])
    require(parts[4]==[108619776,815519744] and parts[6]==[963985408,33552384],"layout")
    with open("/dev/sdd7","rb",buffering=0) as src:
        require(src.read(4096)[-10:]==b"SWAPSPACE2","swap header")
    return dict(data=fsid("/dev/sdd5"),swap=fsid("/dev/sdd7"),size=SIZE,parts=parts,disk="sdd",anchor=root.st_ino)


def create(enrollment):
    require(inspect()=={k:v for k,v in enrollment.items() if k!="home"},"mismatch")
    ident=str(uuid.UUID(enrollment["home"]))
    require(ident not in (enrollment["data"],enrollment["swap"]),"duplicate")
    fs=os.statvfs(str(DATA))
    require(fs.f_frsize*fs.f_bavail>SIZE+32*1024**3,"space")
    require(any(p.read_text().strip()=="1" for p in Path("/sys/class/power_supply").glob("*/online")),"power")
    os.umask(0o077)
    FOLDER.mkdir(mode=0o700)
    fd=os.open(str(IMAGE),os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_size==0 and s.st_nlink==1 and
                s.st_dev==DATA.stat().st_dev,"new file")
        os.posix_fallocate(fd,0,SIZE)
        os.fsync(fd)
        require(os.path.samestat(s,IMAGE.lstat()) and os.fstat(fd).st_blocks*512>=SIZE,"allocation")
        tool("/sbin/mke2fs","-q","-F","-t","ext4","-b","4096","-U",ident,"-L","KirinHome",
             "-E","root_owner=1000:1000,nodiscard,lazy_itable_init=0,lazy_journal_init=0",str(IMAGE))
        os.fsync(fd)
        require(os.path.samestat(s,IMAGE.lstat()) and fsid(IMAGE)==ident,"format")
        # mke2fs may punch holes while zeroing metadata, even with nodiscard.
        os.posix_fallocate(fd,0,SIZE)
        os.fsync(fd)
    finally:
        os.close(fd)
    for d in (FOLDER,ANCHOR):
        fd=os.open(str(d),os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def verify(spec,reserve=False):
    require(inspect()=={k:v for k,v in spec.items() if k!="home"},"device")
    require(FOLDER.resolve()==FOLDER and FOLDER.stat().st_uid==0 and
            stat.S_IMODE(FOLDER.stat().st_mode)==0o700,"directory")
    info=IMAGE.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==0 and stat.S_IMODE(info.st_mode)==0o600
            and info.st_nlink==1 and info.st_dev==DATA.stat().st_dev and
            info.st_size==SIZE and fsid(IMAGE)==spec["home"],"image")
    if reserve and info.st_blocks*512<SIZE:
        fs=os.statvfs(str(DATA))
        require(fs.f_frsize*fs.f_bavail>SIZE+32*1024**3,"space")
        tool("/sbin/e2fsck","-fn",str(IMAGE))
        fd=os.open(str(IMAGE),os.O_RDWR|os.O_NOFOLLOW)
        try:
            require(os.path.samestat(info,os.fstat(fd)),"image changed")
            os.posix_fallocate(fd,0,SIZE)
            os.fsync(fd)
        finally:
            os.close(fd)
    require(IMAGE.lstat().st_blocks*512>=SIZE and fsid(IMAGE)==spec["home"],"reservation")
    tool("/sbin/e2fsck","-fn",str(IMAGE))


def main():
    os.environ.update(PATH="/usr/sbin:/usr/bin:/sbin:/bin", LC_ALL="C")
    mode=sys.argv[1]
    if mode=="inspect":
        found=inspect()
        found["available"]=not os.path.lexists(str(FOLDER))
        if not found["available"] and FOLDER.resolve()==FOLDER and IMAGE.exists():
            st=IMAGE.lstat()
            print("KIRIN-FILE",st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode),st.st_nlink,st.st_size,st.st_blocks*512)
        print("KIRIN-INSPECT",json.dumps(found))
    elif mode in ("create","verify","reserve"):
        spec=json.loads(sys.argv[2])
        if mode=="create":
            create(spec)
        verify(spec,mode=="reserve")
        print("KIRIN-HOME-VERIFIED")


if __name__=="__main__":
    try:
        main()
    except Exception as error:
        import traceback
        frames=traceback.extract_tb(sys.exc_info()[2])
        print("KIRIN-HOME-ERROR",type(error).__name__,",".join(str(p.lineno) for p in frames if p.filename=="<string>"),
              getattr(error,"returncode",0),getattr(error,"errno",0))
