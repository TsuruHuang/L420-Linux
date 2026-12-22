"""Read-only Independent probe. Requires a private mount namespace and protected OEM volumes."""
import contextlib
import hashlib
import zlib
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
                          env={'LC_ALL':'C','TMPDIR':'/run','PATH':'/usr/sbin:/usr/bin:/sbin:/bin'})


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





def emit(key, value):
    print('VOLUME',key,json.dumps(value,sort_keys=True,separators=(',',':')),flush=True)


def regular(p, limit):
    return (p.is_file() and not p.is_symlink() and p.resolve()==p
            and p.stat().st_size<=limit)


@contextlib.contextmanager
def readonly(n):
    guard()
    check(n in (2,3,6))
    dev='/dev/sdd'+str(n)
    root=Path(tempfile.mkdtemp(prefix='compat-',dir='/run'))
    try:
        ok('mount','-n','-i','-t','ext4','-o','ro,noload,noexec,nodev,nosuid,noatime',dev,str(root))
        try:
            check(root.stat().st_dev==os.stat(dev).st_rdev and os.statvfs(root).f_flag & os.ST_RDONLY)
            yield root
        finally:
            ok('umount','-n',str(root))
    finally:
        root.rmdir()
    guard()


def start():
    os.chdir('/')
    os.umask(0o077)
    cfg,_=guard()
    ids={}
    for n in (2,3,4,5,6,8):
        with open('/dev/sdd'+str(n),'rb',buffering=0) as f:
            page=f.read(4096)
        if page[1080:1082]==b'\x53\xef':
            ids[str(uuid.UUID(bytes=page[1128:1144]))]=n
    ids[cfg['swap']]=7
    return ids


def part_report(header):
    # The source is the beginning of a factory file. No file content is returned.
    at=header.find(b'partclone-image')
    if at<0:
        return {'partclone':False}
    data=header[at:]
    if len(data)<110:return {'truncated':True}
    result=dict(offset=at,v2=data[30:34]==b'0002',le=data[34:36]==b'\xde\xc0',
                extfs=data[36:41]==b'EXTFS')
    if not (result['v2'] and result['le'] and result['extfs']):
        return result
    size,blocks,sb_used,used,block=struct.unpack_from('<QQQQI',data,52)
    opts=struct.unpack_from('<IHHHHIBB',data,88)
    result.update(bytes=size,blocks=blocks,used=used,sb_used=sb_used,block=block,options=opts)
    if not (block in (1024,2048,4096) and 1<=blocks<=2**25 and 1<=used<=blocks
            and size==blocks*block and opts[0]==18 and opts[-1]==1):
        return result

    def crc(buf):
        return zlib.crc32(buf)^0xffffffff

    n=(blocks+7)//8
    result['head_crc']=crc(data[:106])==struct.unpack_from('<I',data,106)[0]
    if not result['head_crc']:
        return result
    for width,padding in [(0,0),(8192,8),(4096,8),(16384,8),(8192,4),(65536,8),(1048576,8)]:
        view=data if not width else b''.join(data[i:i+width] for i in range(0,len(data),width+padding))
        bitmap=view[110:110+n]
        if len(view)<114+n:continue
        bits=int.from_bytes(bitmap,'little')
        actual=bits.bit_count()
        match=crc(bitmap)==struct.unpack_from('<I',view,110+n)[0]
        if not width:
            result['raw_count']=actual
            result['raw_map_crc']=match
        if match and actual==used and bits.bit_length()<=blocks:
            # Cross-check both counts and the highest occupied byte without converting the map to an integer.
            tail=bitmap[((12<<30)//block)//8:]
            check(sum(b.bit_count() for b in tail)==(bits>>((12<<30)//block)).bit_count())
            nonzero=bitmap.rstrip(b'\0')
            check(nonzero and (len(nonzero)-1)*8+nonzero[-1].bit_length()==bits.bit_length())
            result.update(width=width,padding=padding,last_byte_exclusive=bits.bit_length()*block,
                          beyond_12g=(bits>>((12<<30)//block)).bit_count(),map_verified=True)
            break
    return result


def initrd(p,ids):
    # Decode in memory. No extraction or execution.
    import ctypes
    lib=ctypes.CDLL('/usr/lib/aarch64-linux-gnu/liblz4.so.1')
    lib.LZ4_decompress_safe.argtypes=(ctypes.c_char_p,ctypes.c_void_p,ctypes.c_int,ctypes.c_int)
    check(regular(p,50<<20))
    src=p.read_bytes()
    check(src.startswith(b'\x02\x21\x4c\x18'))
    pos=4
    out=bytearray()
    temp=ctypes.create_string_buffer(8<<20)
    while pos<len(src):
        count=struct.unpack_from('<I',src,pos)[0]
        pos+=4
        check(0<count<9<<20 and pos+count<=len(src))
        n=lib.LZ4_decompress_safe(src[pos:pos+count],temp,count,len(temp))
        check(n>0 and len(out)+n<=256<<20)
        out.extend(temp.raw[:n])
        pos+=count
    pos=0
    conf=0
    found=[]
    entries=0
    while pos<len(out):
        if not out[pos]:pos+=1;continue
        check(out[pos:pos+6] in (b'070701',b'070702'))
        length,ns=(int(out[pos+j:pos+j+8],16) for j in (54,94))
        pos+=110
        check(1<=ns<=4096 and pos+ns<=len(out))
        fn=out[pos:pos+ns-1].decode('ascii',errors='ignore').removeprefix('./')
        pos=(pos+ns+3)&~3
        check(pos+length<=len(out))
        if fn.startswith('conf/') and length<=8192:
            if any(old.encode() in out[pos:pos+length] for old,num in ids.items() if num==7):
                conf+=1
        if re.search('resume|recover|clone|scripts/live$',fn) and re.fullmatch('[a-zA-Z0-9_./-]{2,65}',fn):
            found.append(fn)
        entries+=1
        pos=(pos+length+3)&~3
    emit('initrd',[entries,conf])
    for name in found[:12]:emit('init',name)


def inspect_live(p):
    check(regular(p,512<<20))
    with p.open('rb') as f:
        check(f.read(4)==b'hsqs')
    listing=ok('unsquashfs','-processors','1','-lln',str(p))
    files={}
    for line in listing.decode('ascii',errors='ignore').splitlines():
        m=re.match(r'^-[-rwxSsTt]{9}\s+\S+\s+(\d+)\s+.*?squashfs-root/([A-Za-z0-9_.+/-]+)$',line)
        if not m:continue
        name=m[2]
        if not 0<int(m[1])<24<<20 or '..' in name:continue
        if not name.startswith(('usr/bin/','usr/sbin/','usr/lib/','lib/','bin/','sbin/','opt/','etc/','root/','usr/share/deepin')):continue
        if name.endswith(('.qm','.desktop','.po','.png','.svg','.jpg','.ttf','.mo','.pyc')):continue
        if re.search(r'(recovery|clone|backup|restore|factory|resize2fs|parted|sfdisk|rescue)',name,re.I):
            files[name]=int(m[1])
    emit('live_matches',len(files))
    for name in sorted(files)[:70]:
        if not (re.search('deepin.*(?:backup|clone|recover|restore)|dde.*(?:backup|recover)|[.]sh$|partclone[.](?:extfs|restore)$|/resize2fs$|/recovery|factory',name,re.I) or name.startswith('opt/')):
            continue
        emit('file',[Path(name).name,files[name]])
        if files[name]>14<<20 or 'partclone.' in name or name.endswith('/resize2fs'):continue
        p0=run('unsquashfs','-processors','1','-cat',str(p),name)
        if p0.returncode or len(p0.stdout)!=files[name]:
            emit('unavailable',True)
            continue
        data=p0.stdout.lower()
        terms=['partclone','partclone.restore','resize2fs','e2fsck','mkfs.ext4','sfdisk','no_check','--no_check',
               'growpart','deepin-clone','deepin-recovery-tool','not enough total capacity','no enough total',
               'system.dim','boot.dim','system.info','/recovery','shrink','expanded','source size','target size',
               'target partition','mountpoint','getpartitionsize','image size','device size','larger','smaller',
               'too small','partition size','partition is too','restorepartition','/dev/loop','losetup',
               'rsync','parted','blockdev','clone partition','ext4','/dev/sdd']
        emit('refs',[k for k in terms if k.encode() in data])
        if data.startswith(b'#!'):
            for ln in data.splitlines()[:1500]:
                if any(v in ln for v in (b'resize2fs',b'partclone',b'deepin-clone',b'system.dim',b'deepin-recovery-tool')):
                    emit('script_ops',[k for k in terms+[' -r ',' -s ',' -c ',' -f ',' -o ',' -m ','restore','backup'] if k.encode() in ln])


def live(ids):
    with readonly(2) as root:
        grub=root/'grub/grub.cfg'
        check(regular(grub,1<<20))
        rows=[ln for ln in grub.read_text().splitlines() if 'live-media-path=' in ln and 'vmlinuz' in ln and 'kirin_' not in ln]
        check(len(rows)==1 and any(n==3 and s in rows[0] for s,n in ids.items()))
        emit('resume7',sum('resume=/dev/sdd7' in ln and 'vmlinuz' in ln for ln in grub.read_text().splitlines()))
        initrd(root/'initrd.img-5.4.96-arm64-desktop',ids)
        loc=rows[0].split('live-media-path=')[1].split()[0].strip('"\'')
        check(re.fullmatch('[a-zA-Z_.0-9/-]{1,120}',loc) and '..' not in loc)
    with readonly(3) as root:
        config=root/'etc/deepin/ab-recovery.json'
        check(regular(config,4096))
        ab=json.loads(config.read_bytes())
        for k in ('Current','Backup'):
            emit(k,[n for s,n in ids.items() if s in str(ab[k])])
        binary=root/'usr/lib/deepin-daemon/ab-recovery'
        check(regular(binary,16<<20))
        body=binary.read_bytes().lower()
        emit('ab_strings',[word for word in ('rsync','--delete-after','--exclude','main.runrsync','main.restore')
                           if word.encode() in body])
        d=root/loc.lstrip('/')
        check(d.resolve()==d and d.is_dir())
        matches=[p for p in d.iterdir() if regular(p,512<<20) and p.stat().st_size==316665856]
        check(len(matches)==1)
        inspect_live(matches[0])


def inspect_image(root,name,ids):
    check(name in ('system','boot'))
    base=root/'backup'
    p=base/(name+'.dim')
    meta=base/(name+'.info')
    sig=base/(name+'.md5')
    check(regular(p,10<<30) and regular(meta,512) and regular(sig,512))
    tokens=sig.read_bytes().split()
    check(len(tokens)==2 and tokens[1].lstrip(b'*')==p.name.encode()
          and re.fullmatch(rb'[0-9a-fA-F]{32}',tokens[0]))
    with p.open('rb') as f:
        header=f.read(4<<20)
        info=part_report(header)
        h=hashlib.md5(header)
        for data in iter(lambda:f.read(2<<20),b''):
            h.update(data)
    info.update(md5_match=h.hexdigest().encode()==tokens[0].lower(),file_bytes=p.stat().st_size,
                slot=ids.get(meta.read_text().strip().lower()))
    for k,v in info.items():emit(name+'.'+k,v)


def main():
    ids=start()
    live(ids)
    with readonly(6) as root:
        for name in ('system','boot'):
            inspect_image(root,name,ids)
    print('FINISHED detached and read only')


if __name__=='__main__':
    main()
