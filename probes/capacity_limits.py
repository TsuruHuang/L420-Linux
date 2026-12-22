"""Independent only: estimate unmounted OEM ext4 volumes using bounded tmpfs metadata.
Run in a private mount namespace. No repair, formatting, swap activation or disk changes.
"""
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile
import uuid


def check(ok):
    if not ok:
        raise RuntimeError('unexpected volume or private workspace')


def run(*argv):
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=90,
                          env={'LC_ALL':'C','PATH':'/usr/sbin:/usr/bin:/sbin:/bin'})


def ok(*argv):
    p = run(*argv)
    check(p.returncode == 0)
    return p.stdout


def guard():
    check(os.getuid() == 0 and Path('/proc/1/ns/mnt').stat().st_ino != Path('/proc/self/ns/mnt').stat().st_ino)
    check('kirin_partition' in Path('/proc/cmdline').read_text().split()
          and Path('/etc/kirin/partition-v1').read_bytes() == b'jammy-independent-1\n'
          and ok('findmnt','-nro','SOURCE,FSTYPE','-M','/').strip() == b'/dev/sdd8 ext4'
          and ok('findmnt','-nro','FSTYPE','-M','/run').strip() == b'tmpfs'
          and ok('findmnt','-nro','PROPAGATION','-M','/').strip() == b'private')
    check(len(Path('/proc/swaps').read_text().splitlines()) == 1 and
          Path('/sys/power/resume').read_text().strip() == '0:0')
    cfg = json.loads(Path('/run/initramfs/etc/kirin/preview.json').read_bytes())
    check(cfg['disk'] == 'sdd' and len(cfg['parts']) == 8 and not Path('/sys/class/block/sdd9').exists())
    for n in (1,2,3,4,6,7):
        node = Path('/sys/class/block/sdd') / ('sdd'+str(n))
        dev = Path('/dev')/node.name
        st = dev.lstat()
        check(stat.S_ISBLK(st.st_mode) and (node/'dev').read_text().strip()
              == f'{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}' and int((node/'ro').read_text()) == 1)
        check([int((node/s).read_text()) for s in ('start','size')] == cfg['parts'][n-1]
              and not any((node/'holders').iterdir()) and not (Path('/sys/fs/ext4')/node.name).exists())
    with open('/dev/sdd7','rb',buffering=0) as f:
        page = f.read(4096)
    check(page[1036:1052] == uuid.UUID(cfg['swap']).bytes and page[-10:] == b'SWAPSPACE2')
    check(int(re.search(r'MemAvailable:\s+(\d+)',Path('/proc/meminfo').read_text()).group(1)) > 4*1024**2)
    return cfg, struct.unpack_from('<III',page,1024)


def estimate(dev, work, size):
    check(dev in ('/dev/sdd3','/dev/sdd4','/dev/sdd6'))
    with open(dev, 'rb', buffering=0) as f:
        sb = f.read(4096)[1024:2048]
    word = lambda n: struct.unpack_from('<I',sb,n)[0]
    check(sb[56:60] == b'\x53\xef\x01\x00' and word(24)==2 and word(4)*4096 == size
          and not word(96)&4 and not any(word(i) for i in (232,336,404)))
    data = dict(allocated_blocks=word(4)-word(12),inodes_used=word(0)-word(16),reserved=word(8))
    check(work.resolve()==work and work.is_mount() and
          ok('findmnt','-nro','FSTYPE','-M',str(work)).strip()==b'tmpfs' and
          os.statvfs(work).f_blocks*os.statvfs(work).f_frsize <= 768<<20)
    img=work/('metadata-'+dev[-1])
    check(not os.path.lexists(img))
    try:
        p=run('e2image','-r',dev,str(img))
        data['metadata_status']=p.returncode
        if not p.returncode:
            s=img.lstat()
            check(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_dev==work.stat().st_dev and s.st_size==size)
            data['metadata_allocated']=s.st_blocks*512
            data['copy_check']=run('e2fsck','-fn',str(img)).returncode
            p=run('resize2fs','-P',str(img))
            m=re.search(rb'Estimated minimum size of the filesystem:\s+(\d+)',p.stdout)
            data['estimate_blocks']=int(m.group(1)) if p.returncode==0 and m else None
    finally:
        if img.is_file() and not img.is_symlink() and img.stat().st_dev==work.stat().st_dev:
            img.unlink()
    return data


def small(root, name):
    p=root/name
    if p.is_symlink() or not p.is_file() or p.resolve()!=p or p.stat().st_size>65536:
        return ''
    return p.read_text(errors='replace')


def uos(root, cfg, blank):
    info={}
    tab=small(root,'etc/fstab')
    swaps=[r.split() for r in tab.splitlines() if len(r.split())>=4 and not r.lstrip().startswith('#')
           and r.split()[2]=='swap']
    info['fstab_swaps']=len(swaps)
    info['fstab_matches']=any(row[0] in ('/dev/sdd7','UUID='+cfg['swap'],'LABEL=SWAP') for row in swaps)
    info['noauto']=any('noauto' in row[3].split(',') for row in swaps)
    info['recovery_mount']=any(len(r.split())>=3 and r.split()[1]=='/recovery' for r in tab.splitlines())
    info['resume_config_match']=cfg['swap'] in small(root,'etc/initramfs-tools/conf.d/resume')
    info['ab_config']=bool(small(root,'etc/deepin/ab-recovery.json'))
    p=run('rsync','-axnX','--stats','--no-human-readable',str(root)+'/',str(blank)+'/')
    info['dry_status']=p.returncode
    for key,pattern in [('rsync_bytes',rb'Total file size: (\d+) bytes'),('rsync_items',rb'Number of files: (\d+)')]:
        m=re.search(pattern,p.stdout)
        if m:
            info[key]=int(m.group(1))
    return info


def recovery(root):
    rows=[]
    signs={b'hsqs':'squashfs',b'partclone-image':'partclone',b'\x28\xb5\x2f\xfd':'zstd',
           b'\x1f\x8b':'gzip', b'PK\x03\x04':'zip', b'\xfd7zXZ':'xz',b'BZh':'bzip2',
           b'\x04\x22\x4d\x18':'lz4',b'070701':'cpio', b'WIM\x00':'wim'}
    total=count=inside=0
    dates=[]
    for folder,dirs,files in os.walk(root,followlinks=False):
        for name in files:
            file=Path(folder)/name
            s=file.lstat()
            if not stat.S_ISREG(s.st_mode):continue
            count+=1
            total+=s.st_size
            if file.relative_to(root).parts[0]!='backup':continue
            inside+=s.st_size
            dates.append(s.st_mtime_ns//86400000000000)
            if len(rows)>=24:continue
            with file.open('rb') as f:
                header=f.read(4096)
            kind=next((k for magic,k in signs.items() if header.startswith(magic)),None)
            if not kind and header[257:262]==b'ustar':kind='tar'
            if not kind and header[1080:1082]==b'\x53\xef':kind='ext4'
            suffix=file.suffix.lower()
            if suffix not in ('.xz','.img','.iso','.sfs','.gz','.squashfs','.zst','.tar','.ini',
                              '.json','.txt','.conf','.cfg','.md5','.xml','.info','.bak','.dat','.log',
                              '.lz4','.partclone','.sha256','.bin','.efi','.cpio','.deb','.wim'):
                suffix='other'
            keys=[]
            if s.st_size<65536 and not kind:
                keys=[x for x in ('size','fstype','swap','partclone','partition','roota','rootb',
                                  'backup','restore','squashfs','uuid','disk','boot','version','system',
                                  'ext4','data','user','recovery','image','initrd','factory','tar')
                      if x.encode() in header.lower()]
            rows.append([s.st_size,suffix,kind,keys])
    return dict(regular_files=count,logical_bytes=total,backup_bytes=inside,backup_files=len(dates),
                modification_days=len(set(dates)),backup_shapes=sorted(rows,reverse=True,key=lambda r:r[0]))


def main():
    os.chdir('/')
    os.umask(0o077)
    cfg,swap=guard()
    print('VOLUME swap_page_fields',*swap, 'partition_pages',cfg['parts'][6][1]//8)
    work=Path(tempfile.mkdtemp(prefix='limits-',dir='/run'))
    try:
        ok('mount','-n','-i','-t','tmpfs','-o','size=768m,nodev,nosuid,noexec,mode=0700','tmpfs',str(work))
        try:
            root=work/'volume'
            blank=work/'blank'
            root.mkdir()
            blank.mkdir()
            for n in (6,4,3):
                guard()
                dev='/dev/sdd'+str(n)
                info=estimate(dev,work,cfg['parts'][n-1][1]*512)
                print('VOLUME',n,json.dumps(info),flush=True)
                ok('mount','-n','-i','-t','ext4','-o','ro,noload,noexec,nodev,nosuid,noatime',dev,str(root))
                try:
                    check(root.stat().st_dev==os.stat(dev).st_rdev and os.statvfs(root).f_flag & os.ST_RDONLY)
                    if n==6:report=recovery(root)
                    elif n==4:report=dict(backup_marker=(root/'.deepin-ab-recovery-backup').exists(),
                        top_entries_excluding_lost_found=sum(1 for p in root.iterdir() if p.name!='lost+found'))
                    else:report=uos(root,cfg,blank)
                    print('VOLUME content',n,json.dumps(report,separators=(',',':')),flush=True)
                finally:
                    ok('umount','-n',str(root))
                guard()
        finally:
            ok('umount','-n',str(work))
    finally:
        work.rmdir()
    guard()
    print('FINISHED detached and read only')


if __name__=='__main__':
    main()
