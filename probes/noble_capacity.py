"""Measure enrolled GNOME volumes through a private read-only view, one RAM copy per run."""
import contextlib
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import traceback
import uuid


def need(ok, message):
    if not ok:
        raise ValueError(message)


def cmd(*args, cwd='/', seconds=80):
    p = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds)
    if p.returncode == 1 and args == ('e2fsck','-fp','trial'):
        ram_only(cwd,cwd/'trial')
        record('corrected_in_memory',True)
        return p.stdout
    if p.returncode and args[0] in ('resize2fs','e2fsck'):
        messages = re.findall(rb'No space left on device|Read-only file system|Invalid argument|'
                              rb'Permission denied|File too large|Operation not permitted|'
                              rb'short read|Cannot allocate memory|Input/output error|'
                              rb'No such file or directory|Please run|is too small|busy',p.stderr+p.stdout,re.I)
        record('tool', [m.decode() for m in messages[:3]])
        if cwd != '/':
            record('ram_left', os.statvfs(cwd).f_bavail*4096)
    need(p.returncode == 0, Path(args[0]).name + ' status ' + str(p.returncode))
    return p.stdout


def header(path):
    with path.open('rb') as f:
        sb = f.read(2048)[1024:]

    def word(i):
        return int.from_bytes(sb[i:i+4], 'little')

    need(sb[56:60] == bytes.fromhex('53ef0100') and word(24) == 2 and not word(96) & 4
         and not word(100) & 512 and word(336) == word(340) == word(344) == 0, 'ext4 state')
    return dict(blocks=word(4), free=word(12), reserved=word(8), used_inodes=word(0)-word(16),
                inodes=word(0)), str(uuid.UUID(bytes=sb[104:120]))


def stamp(p):
    s = p.lstat()
    return (s.st_dev,s.st_ino,s.st_size,s.st_blocks,s.st_mode,s.st_mtime_ns,s.st_ctime_ns)


@contextlib.contextmanager
def view():
    with tempfile.TemporaryDirectory(dir='/run') as d:
        cmd('mount','-in','-t','ext4','-o','rw,errors=remount-ro,nosuid,nodev,noexec,noatime','/dev/sdd5',d)
        try:
            cmd('mount','-in','-o','remount,bind,ro,nodev,nosuid,noexec,noatime',d)
            folder = Path(d)/'root/.kirin-ubuntu-v1'
            need(os.statvfs(d).f_flag & os.ST_RDONLY and Path(d).is_mount()
                 and folder.resolve() == folder and folder.stat().st_dev == Path('/dev/sdd5').stat().st_rdev
                 and folder.stat().st_uid == 0 and stat.S_IMODE(folder.stat().st_mode) == 0o700, 'view')
            yield folder
        finally:
            cmd('umount','-n',d)


def inspect(folder, kind, enrollment):
    ids = []
    for name, size in [('system',32),('home',16)]:
        path = folder/(name+'.img')
        s = path.lstat()
        need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == s.st_gid == 0
             and stat.S_IMODE(s.st_mode) == 0o600 and s.st_dev == folder.stat().st_dev
             and s.st_size == size<<30 and s.st_blocks*512 >= s.st_size, 'source shape')
        info, ident = header(path)
        need(info['blocks']*4096 == s.st_size and not cmd('losetup','-j',str(path)), 'source busy')
        ids.append(ident)
    need(hashlib.sha256(json.dumps([folder.parent.stat().st_ino,*ids]).encode()).hexdigest()
         == enrollment, 'paired images')
    return folder/(kind+'.img')


def markers(path, kind, ident):
    def read(name):
        return cmd('debugfs','-R','cat '+name, str(path)).strip()
    if kind == 'system':
        need(read('/etc/kirin/system-id') == ident.encode(), 'system enrollment')
        return dict(gnome=read('/.workstation-v1/etc/kirin/workstation-copy') == b'1'
                    and read('/.workstation-v1/etc/kirin/system-id') == ident.encode(),
                    desktop=read('/.noble-desktop-v1/etc/kirin/installed') == ident.encode())
    sizes = []
    for name in ('minimal.squashfs','minimal.zh.squashfs'):
        data = cmd('debugfs','-R','stat /.kirin-noble-source/'+name, str(path))
        match = re.search(rb'\bSize:\s*(\d+)', data)
        sizes.append(int(match[1]) if match else None)
    return dict(old_install_sources=sizes)


def estimate(path):
    line = cmd('resize2fs','-P',str(path))
    need(b'Estimated minimum size' in line, 'estimate')
    return int(line.split()[-1])


def record(label, value):
    print('CHECK',label,json.dumps(value,separators=(',',':')),flush=True)


def ram_only(d, path):
    need(path == d/'trial' and d.parent == Path('/run') and d.is_mount() and path.resolve() == path
         and path.stat().st_dev == d.stat().st_dev and path.is_file() and path.stat().st_nlink == 1
         and cmd('findmnt','-nro','FSTYPE','-M',str(d)).strip() == b'tmpfs', 'RAM only')


def occupied(table,info):
    """Validate the complete group map before copying only allocated 4 KiB blocks."""
    spans = []
    cursor = 0
    for section in re.split(rb'\nGroup \d+: ',table)[1:]:
        first, last = map(int,re.search(rb'\(Blocks (\d+)-(\d+)\)', section).groups())
        need(first == cursor and first <= last < info['blocks'], 'group bounds')
        free = int(re.search(rb'(\d+) free blocks?,',section)[1])
        count = 0
        line = re.search(rb'^\s*Free blocks:(.*)$',section,re.M)[1].strip()
        for value in line.split(b',') if line else []:
            lo,*end = map(int,value.strip().split(b'-'))
            hi = end[0] if end else lo
            need(len(end) <= 1 and cursor <= lo <= hi <= last, 'free range')
            if lo > cursor:
                spans.append((cursor,lo))
            cursor = hi + 1
            count += hi-lo+1
        need(count == free, 'group bitmap')
        if cursor <= last:
            spans.append((cursor,last+1))
        cursor = last + 1
    total = sum(end-begin for begin,end in spans)
    record('bitmap',[cursor,total,len(spans)])
    need(cursor == info['blocks'] and 1 < total < 7*262144, 'incomplete bitmap')
    return spans


def ram_copy(src,path,info):
    spans = occupied(cmd('dumpe2fs',str(src)),info)
    with src.open('rb',buffering=0) as f, path.open('xb',buffering=0) as out:
        need(os.fstat(out.fileno()).st_dev != os.fstat(f.fileno()).st_dev, 'copy device')
        out.truncate(info['blocks']*4096)
        for start,end in spans:
            f.seek(start*4096)
            out.seek(start*4096)
            for i in range(start,end,1024):
                size = min(1024,end-i)*4096
                data = f.read(size)
                need(len(data) == size and out.write(data) == size,'copy')


def tree_sizes(path):
    """Read project directories only. Use directory numbers as debugfs inputs, never file names."""
    groups = cmd('dumpe2fs','-g',str(path)).splitlines()
    tables = [int(line.split(b':')[-1]) for line in groups if re.match(rb'^\d+:',line)]
    with path.open('rb') as volume:
        sb = volume.read(2048)[1024:]
        per = int.from_bytes(sb[40:44],'little')
        length = int.from_bytes(sb[88:90],'little')
        need(0 < per <= 32768 and length in (128,256,512), 'inode table')
        cache = {}

        def allocated(num):
            group,index = divmod(num-1,per)
            if group not in cache:
                volume.seek(tables[group]*4096)
                cache[group] = volume.read(length*per)
            pos = index*length
            inode = cache[group][pos:pos+length]
            need(len(inode)==length and not int.from_bytes(inode[32:36],'little') & 0x40000
                 and inode[116:118] == b'\0\0', 'large inode')
            return int.from_bytes(inode[28:32],'little')*512

        def walk(root):
            info = cmd('debugfs','-R','stat '+root,str(path))
            first = int(re.search(rb'Inode:\s*(\d+)\s+Type: directory',info)[1])
            queue = [first]
            seen = {first}
            count = 0
            while queue:
                batch,queue = queue[:384],queue[384:]
                script = ''.join('ls -p <'+str(i)+'>\n' for i in batch)
                r = subprocess.run(['debugfs','-f','-',str(path)],input=script.encode(),
                                   capture_output=True,timeout=20,check=True)
                dots = 0
                for line in r.stdout.splitlines():
                    if not line.startswith(b'/'):
                        continue
                    row = line.split(b'/')
                    num = int(row[1])
                    if num == 0:
                        continue
                    if row[5] == b'.':
                        dots += 1
                    if row[5] in (b'.',b'..') or num in seen:
                        continue
                    seen.add(num)
                    if stat.S_ISDIR(int(row[2],8)):
                        queue.append(num)
                need(dots == len(batch), 'incomplete directory listing')
                count += dots
                need(len(seen) <= 250000, 'unexpected file count')
            return seen,count

        for label,folder in [('active','/.workstation-v1'),('old','/.noble-desktop-v1')]:
            nodes,dirs = walk(folder)
            record(label,dict(inodes=len(nodes),dirs=dirs,allocated=sum(map(allocated,nodes))))


def trial(d, kind, enrollment, target):
    path = d/'trial'
    with view() as folder:
        src = inspect(folder,kind,enrollment)
        before = stamp(src)
        original, fid = header(src)
        need(0 < original['blocks']-original['free'] < 3*262144, 'growth')
        check = cmd('e2fsck','-fn',str(src))
        record('fsck_blocks', [int(z) for z in re.findall(rb'(\d+)/\d+ blocks',check)])
        record('fsck_notes', [line[:115].decode('ascii',errors='ignore') for line in check.splitlines()
               if line.startswith((b'Free blocks count',b'Free inodes count',b'Pass 5',b'Fix?',b'Block bitmap'))][:8])
        record('original', original)
        flags = markers(src,kind,fid)
        record('markers',flags)
        need(not os.path.lexists(path) and d.is_mount()
             and cmd('findmnt','-nro','FSTYPE','-M',str(d)).strip() == b'tmpfs', 'private scratch')
        ram_copy(src,path,original)
        need(stamp(src) == before, 'source changed')
    ram_only(d,path)
    need(header(path) == (original,fid) and markers(path,kind,fid) == flags, 'copy mismatch')
    cmd('e2fsck','-fn','trial',cwd=d)
    record('copy',dict(allocated=path.stat().st_blocks*512,estimated_blocks=estimate(path)))
    # All writes use a literal basename on the private memory filesystem. No loop mounts.
    ram_only(d,path)
    cmd('e2fsck','-fp','trial',cwd=d)
    verify(d)
    corrected, check_id = header(path)
    need(check_id == fid and corrected['blocks']-corrected['free'] == path.stat().st_blocks//8, 'copy totals')
    record('checked',dict(**corrected,estimate=estimate(path)))
    if kind == 'system' and target == '10G':
        tree_sizes(path)
    ram_only(d,path)
    if target == 'min':
        cmd('resize2fs','-M','trial',cwd=d)
    else:
        cmd('resize2fs','trial',target,cwd=d)
    verify(d)
    info, after_id = header(path)
    need(after_id == fid and info['used_inodes'] == corrected['used_inodes']
         and markers(path,kind,fid) == flags and path.stat().st_size == info['blocks']*4096, 'readback')
    record('resized',dict(**info,estimate_again=estimate(path)))
    if target == 'min':
        for attempt in range(5):
            predicted = estimate(path)
            if predicted >= info['blocks']:
                break
            ram_only(d,path)
            cmd('e2fsck','-fp','trial',cwd=d)
            cmd('resize2fs','-M','trial',cwd=d)
            verify(d)
            prior = info['blocks']
            info, after_id = header(path)
            need(info['blocks'] <= prior and after_id == fid and info['used_inodes'] == corrected['used_inodes']
                 and markers(path,kind,fid) == flags and path.stat().st_size == info['blocks']*4096,
                 'repeat shrink')
            record('repeat',dict(**info,estimate_again=estimate(path)))
            if info['blocks'] == prior:
                break
        ram_only(d,path)
        with subprocess.Popen(['zstd','-q','-3','-T2','-c','trial'],cwd=d,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
            total = 0
            while chunk := p.stdout.read(1<<20):
                total += len(chunk)
            need(p.wait(timeout=10) == 0 and total > 0, 'compression')
            record('archive_bytes',total)
    with view() as folder:
        need(stamp(inspect(folder,kind,enrollment)) == before, 'original identity')


def verify(d):
    out = cmd('e2fsck','-fn','trial',cwd=d)
    need(b'wrong' not in out and b'Fix?' not in out and b'Pass 5' in out, 'copy fsck')


def main(kind, enrollment, target):
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C')
    try:
        need(kind in ('system','home') and target in ('min','5G','6G','8G','10G'), 'request')
        need(os.getuid() == 0 and 'kirin_partition' in Path('/proc/cmdline').read_text().split()
             and Path('/').stat().st_dev == Path('/dev/sdd8').stat().st_rdev
             and Path('/sys/class/power_supply/Mains/online').read_text().strip() == '1'
             and Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip() == '0'
             and len(Path('/proc/swaps').read_text().splitlines()) == 1
             and Path('/sys/power/resume').read_text().strip() == '0:0','Independent')
        need(int(re.search(r'MemAvailable:\s+(\d+)',Path('/proc/meminfo').read_text())[1]) > 13<<20,
             'memory')
        cmd('/usr/local/bin/kuos','check')
        need(ctypes.CDLL(None).unshare(0x20000) == 0,'namespace')
        cmd('mount','--make-rprivate','/')
        with tempfile.TemporaryDirectory(dir='/run') as scratch:
            cmd('mount','-in','-t','tmpfs','-o','size=9500M,mode=0700,noexec,nosuid,nodev','tmpfs',scratch)
            try:
                trial(Path(scratch),kind,enrollment,target)
            finally:
                cmd('umount','-n',scratch)
        record('verified',[kind,target])
    except BaseException as e:
        print('STOP',str(e) if type(e) == ValueError else type(e).__name__,
              [f.lineno for f in traceback.extract_tb(e.__traceback__)][-6:],flush=True)
        raise SystemExit(1)
