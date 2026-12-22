"""Appended to the reviewed noble_capacity helpers. Read only, no filesystem repairs."""
import struct
import sys


def record(label,value):
    need(label == 'bitmap' and value[1] in (1710424,727317),'unexpected allocation')


def guard():
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C')
    need(os.getuid() == 0 and {'kirin_partition','noresume'} <= set(Path('/proc/cmdline').read_text().split())
         and Path('/').stat().st_dev == Path('/dev/sdd8').stat().st_rdev
         and Path('/sys/class/power_supply/Mains/online').read_text().strip() == '1'
         and Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip() == '0'
         and len(Path('/proc/swaps').read_text().splitlines()) == 1
         and Path('/sys/power/resume').read_text().strip() == '0:0','Independent')
    cmd('/usr/local/bin/kuos','check')
    need(ctypes.CDLL(None).unshare(0x20000)==0,'namespace')
    cmd('mount','--make-rprivate','/')


@contextlib.contextmanager
def scratch():
    need(int(re.search(r'MemAvailable:\s+(\d+)',Path('/proc/meminfo').read_text())[1]) > 11<<20,'RAM')
    with tempfile.TemporaryDirectory(dir='/run') as tmp:
        cmd('mount','-in','-t','tmpfs','-o','size=8500M,mode=0700,noexec,nosuid,nodev','tmpfs',tmp)
        try:
            d=Path(tmp)
            need(d.is_mount() and cmd('findmnt','-nro','FSTYPE','-M',tmp).strip()==b'tmpfs','scratch')
            yield d
        finally:
            cmd('umount','-n',tmp)


def make_copy(d,kind,proof):
    path=d/'trial'
    need(not os.path.lexists(path),'occupied')
    with view() as folder:
        src=inspect(folder,kind,proof)
        mark=stamp(src)
        info,fid=header(src)
        ram_copy(src,path,info)
        need(stamp(src)==mark,'source changed')
    ram_only(d,path)
    need(header(path)==(info,fid),'copy header')
    return list(mark)


def preserve(proof):
    guard()
    stream=sys.stdout.buffer
    for kind in ('system','home'):
        with scratch() as d:
            mark=make_copy(d,kind,proof)
            path=d/'trial'
            cmd('e2fsck','-fn','trial',cwd=d)
            digest=hashlib.sha256()
            with path.open('rb',buffering=0) as f:
                while chunk:=f.read(4<<20):
                    digest.update(chunk)
            raw=digest.hexdigest()
            row=json.dumps(dict(kind=kind,stamp=mark,digest=raw)).encode()
            stream.write(b'NOBLE-READY\n'+struct.pack('>I',len(row))+row)
            h=hashlib.sha256()
            with subprocess.Popen(['zstd','-q','-1','-T2','--check','-c','trial'],cwd=d,
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as z:
                while data:=z.stdout.read(8<<20):
                    h.update(data)
                    stream.write(struct.pack('>I',len(data)))
                    stream.write(data)
                need(z.wait(timeout=20)==0,'archive')
            with view() as folder:
                need(list(stamp(inspect(folder,kind,proof)))==mark,'changed')
            stream.write(bytes(4)+h.digest())
            stream.flush()
    stream.write(b'NOBLE-END\n')
