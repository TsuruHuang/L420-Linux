"""Mount one enrolled, file-backed home. Used only by the Ubuntu RAM trial's PID 1."""
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import time
import uuid

ROOT = Path('/run/kirin-private')
HOLDER = ROOT/'holder'
IMAGE = HOLDER/'root/.kirin-ubuntu-v1/home.img'
HOME = Path('/home/ubuntu')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def command(*args):
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=90).stdout.decode().strip()


def clean_ext4(path, expected):
    # Reject volumes that need recovery before even the first read-only mount.
    with path.open('rb', buffering=0) as source:
        source.seek(1024)
        sb = source.read(1024)
    require(len(sb)==1024 and sb[56:58]==b'\x53\xef','not ext4')
    require(str(uuid.UUID(bytes=sb[104:120]))==expected, 'filesystem identity')
    require(struct.unpack_from('<H',sb,58)[0]==1 and
            not struct.unpack_from('<I',sb,96)[0] & 4 and
            struct.unpack_from('<I',sb,232)[0]==0, 'unclean filesystem')


def check_swap(page, expected):
    require(len(page)==4096 and page[-10:]==b'SWAPSPACE2','swap not idle or unknown')
    require(str(uuid.UUID(bytes=page[1036:1052]))==expected,'swap identity')


def check_image(spec):
    parent=HOLDER.stat()
    require((parent.st_uid,parent.st_gid)==(1000,1000) and stat.S_IMODE(parent.st_mode)==0o755,
            'data owner changed')
    for path in (HOLDER/'root', IMAGE.parent):
        sd=path.lstat()
        require(stat.S_ISDIR(sd.st_mode) and sd.st_uid==0 and sd.st_gid==0 and
                sd.st_dev==parent.st_dev and stat.S_IMODE(sd.st_mode)==0o700,'private directory')
    require((HOLDER/'root').stat().st_ino==spec['anchor'],'holder changed')
    info=IMAGE.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==0
            and stat.S_IMODE(info.st_mode)==0o600 and info.st_dev==HOLDER.stat().st_dev
            and info.st_size==spec['size'] and info.st_blocks*512>=info.st_size,'image shape')
    clean_ext4(IMAGE,spec['home'])


def check_layout(spec):
    args=Path('/proc/cmdline').read_text().split()
    require(all(flag in args for flag in ('kirin_home','noresume','kirin_ram_trial','kirin_terminal'))
            and not any(a.startswith(('resume=','resume_offset=','fsck.','systemd.force-hibernate')) for a in args),
            'boot flags')
    require(len(Path('/proc/swaps').read_text().splitlines())==1,'active swap')
    resume=Path('/sys/power/resume')
    require(not resume.exists() or resume.read_text().strip()=='0:0','resume selected')
    require(os.sysconf('SC_PAGE_SIZE')==4096,'page size')
    disk=spec['disk']
    require(re.fullmatch('[sv]d[a-z]',disk),'device')
    for n,(start,size) in enumerate(spec['parts'],1):
        base=Path('/sys/class/block')/(disk+str(n))
        require(base.resolve().parent.name==disk and int((base/'start').read_text())==start
                and int((base/'size').read_text())==size,'partition geometry')
    with Path('/dev/'+disk+'7').open('rb',buffering=0) as src:
        check_swap(src.read(4096),spec['swap'])
    data=Path('/dev/'+disk+'5')
    clean_ext4(data,spec['data'])
    return data


class Volume:
    def __init__(self):
        self.loop=None
        self.data=None
        self.writable=False

    def start(self):
        require(os.getpid()==1 and os.getuid()==0,'not PID 1')
        spec=json.loads(Path('/etc/kirin/home.json').read_text())
        self.data=check_layout(spec)
        ROOT.mkdir(mode=0o700)
        HOLDER.mkdir(mode=0o700)
        common='nodev,noexec,nosuid,noatime'
        command('mount','-t','ext4','-o','ro,noload,'+common,str(self.data),str(HOLDER))
        check_image(spec)
        command('e2fsck','-f','-n',str(IMAGE))
        command('umount',str(HOLDER))
        require(check_layout(spec)==self.data,'disk changed')
        self.writable=True
        command('mount','-t','ext4','-o','rw,errors=remount-ro,'+common,str(self.data),str(HOLDER))
        check_image(spec)
        self.loop=command('losetup','--find','--show',str(IMAGE))
        require(re.fullmatch(r'/dev/loop[0-9]+',self.loop),'loop mapping')
        command('mount','-t','ext4','-o','rw,nosuid,nodev,noatime,errors=remount-ro',self.loop,str(HOME))
        require(HOME.is_mount() and (HOME.stat().st_uid,HOME.stat().st_gid)==(1000,1000),'home owner')
        HOME.chmod(0o700)
        Path('/run/kirin-home-ready').write_text('home\n')
        print('KIRIN HOME - Files in /home/ubuntu survive a normal restart.',flush=True)

    def close(self):
        if self.writable:
            os.sync()
        if HOME.is_mount():
            command('umount',str(HOME))
        if self.loop:
            backing=Path('/sys/class/block')/Path(self.loop).name/'loop/backing_file'
            if backing.exists():
                command('losetup','-d',self.loop)
            for _ in range(50):
                if not backing.exists():
                    break
                time.sleep(.1)
            require(not backing.exists(),'loop busy')
            self.loop=None
        if HOLDER.is_mount():
            command('umount',str(HOLDER))
        if self.writable:
            os.sync()
            clean_ext4(self.data,json.loads(Path('/etc/kirin/home.json').read_text())['data'])
            self.writable=False
            print('KIRIN HOME - Storage safely closed.',flush=True)
