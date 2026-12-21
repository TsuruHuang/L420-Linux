"""Offline L420 backup. Read-only sender, encrypted Windows storage, bounded readback."""
import getpass
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import win32crypt
import zstandard
from lab.build import check
from scripts import inspect_boot, partition_plan
from trial.home_build import PARTS

CHUNK = 8 << 20
RESERVE = 8 << 30
SEAL_ALLOWANCE = 65536
META_ALLOWANCE = 16 << 20
ORDER = (5, 2, 1)
HERE = Path(__file__).resolve().parents[1]
ROOT = HERE/'references/jammy/disk/offline'
# -a includes all allocated file data. No raw file names, IDs or content on stderr.
SENDER = r"""
import contextlib
stream=sys.stdout.buffer
for n in (5,2,1):
    offline()
    dev='/dev/sdd'+str(n)
    with contextlib.ExitStack() as ctx:
        if n==5:
            source=ctx.enter_context(subprocess.Popen(
                ['/usr/sbin/e2image','-ra',dev,'-'],stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL))
            data_in=source.stdout
        else:
            data_in=ctx.enter_context(open(dev,'rb',buffering=0))
        compressor=ctx.enter_context(subprocess.Popen(
            ['/usr/bin/zstd','-q','-1','-T3','--check','-c'],stdin=data_in,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL))
        data_in.close()
        h=hashlib.sha256()
        while chunk:=compressor.stdout.read(8<<20):
            h.update(chunk)
            stream.write(struct.pack('>I',len(chunk)))
            stream.write(chunk)
        check(compressor.wait()==0,'encoder failed')
        if n==5:
            check(source.wait()==0,'image failed')
    offline()
    stream.write(bytes(4)+h.digest())
    stream.flush()
"""


class CapacityError(ValueError):
    def __init__(self,need,free):
        self.need,self.free=need,free
        super().__init__(f'Backup needs {(need+(1<<30)-1)>>30} GiB free, available {free>>30} GiB')


def require_space(folder,need):
    free=shutil.disk_usage(folder).free
    if free<need:
        raise CapacityError(need,free)


def budget(lengths,parts=None):
    """Allow for encryption, file allocation and small manifests, plus host headroom."""
    check(isinstance(lengths,list) and len(lengths)==len(ORDER),'volume count')
    parts=PARTS if parts is None else parts
    total=RESERVE+META_ALLOWANCE
    for number,length in zip(ORDER,lengths):
        limit=parts[number-1][1]*512
        check(type(length) is int and 0<length<=limit+limit//50+CHUNK,'volume length')
        total+=length+((length+CHUNK-1)//CHUNK)*SEAL_ALLOWANCE
    return total


def recommended(used,image_size,parts=None):
    """Planning hint only. Free blocks are cheap but not free in the compressed stream."""
    parts=PARTS if parts is None else parts
    limit=parts[4][1]*512
    check(type(used) is int and 0<=used<=limit and 0<=image_size<=limit,'Data usage')
    raw=min(limit,used+image_size+(1<<30))
    return budget([n+n//50 for n in (raw,parts[1][1]*512,parts[0][1]*512)],parts)


def plan_space(folder,table,estimate,measure,*,parts=None,size=None):
    require_space(folder,RESERVE+META_ALLOWANCE)
    if not estimate or shutil.disk_usage(folder).free<estimate:
        measured=measure(sender(table,measure=True,size=size))
        check(len(measured)<120,'size report')
        required=budget(json.loads(measured),parts)
        print('Measured backup budget including reserve, GiB:',(required+(1<<30)-1)>>30,flush=True)
        require_space(folder,required)


def read_exact(src, length):
    chunk = src.read(length)
    check(len(chunk) == length, 'incomplete offline stream')
    return chunk


def unseal(path):
    check(not path.is_symlink() and path.is_file() and path.stat().st_size <= CHUNK+65536, 'sealed size')
    return win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1]


def seal(path, chunk):
    protected = win32crypt.CryptProtectData(chunk, 'Kirin offline volume', None, None, None, 1)
    with path.open('xb') as dst:
        dst.write(protected)
        dst.flush()
        os.fsync(dst.fileno())
    check(unseal(path) == chunk, 'encrypted chunk readback')


def receive(src, folder, number, limit, progress=None):
    total = count = 0
    digest = hashlib.sha256()
    tick = 0
    while True:
        length, = struct.unpack('>I', read_exact(src, 4))
        if not length:
            break
        check(length <= CHUNK and total+length <= limit+limit//50+CHUNK and
              count <= limit//CHUNK+limit//CHUNK//50+1, 'oversized stream')
        require_space(folder,RESERVE+length+SEAL_ALLOWANCE+META_ALLOWANCE)
        chunk = read_exact(src, length)
        if count == 0:
            check(chunk.startswith(b'\x28\xb5\x2f\xfd') and
                  zstandard.get_frame_parameters(chunk).has_checksum, 'frame signature')
        digest.update(chunk)
        seal(folder/f'{number}-{count:06}.dpapi', chunk)
        total += length
        count += 1
        if time.monotonic() >= tick:
            print('Backup', number, 'encrypted MiB', total//2**20, flush=True)
            if progress:
                progress(f'正在备份分区 {number}，已加密 {total//2**20} MiB')
            tick = time.monotonic()+(6 if progress else 45)
    check(count > 0 and digest.digest() == read_exact(src, 32), 'sender hash')
    return dict(number=number, count=count, compressed=total, sha256=digest.hexdigest(), size=limit)


class Parts(io.RawIOBase):
    def __init__(self, folder, spec):
        self.folder = folder
        self.spec = spec
        self.idx = self.total = 0
        self.chunk = memoryview(b'')
        self.h = hashlib.sha256()

    def readable(self):
        return True

    def readinto(self, dest):
        if not len(self.chunk):
            if self.idx == self.spec['count']:
                check(self.total == self.spec['compressed'] and self.h.hexdigest() == self.spec['sha256'],
                      'stored volume digest')
                return 0
            path = self.folder/f"{self.spec['number']}-{self.idx:06}.dpapi"
            self.chunk = memoryview(unseal(path))
            self.h.update(self.chunk)
            self.total += len(self.chunk)
            self.idx += 1
        n = min(len(self.chunk),len(dest))
        dest[:n] = self.chunk[:n]
        self.chunk = self.chunk[n:]
        return n


def unpack(folder, spec, output=None, *, progress=None):
    """Decode to a caller-provided stream or verify and discard in bounded memory."""
    total = 0
    src = Parts(folder, spec)
    with zstandard.ZstdDecompressor(max_window_size=32 << 20).stream_reader(
            src, read_across_frames=True, closefd=False) as z:
        while block := z.read(CHUNK):
            total += len(block)
            check(total <= spec['size'], 'decoded volume oversized')
            if progress and (total==spec['size'] or total//(1<<30)!=(total-len(block))//(1<<30)):
                progress(f"读回分区 {spec['number']}   {total*100//spec['size']}%   已解压 {total/(1<<30):.1f} GiB")
            if total == len(block) and spec['number'] in (2,5):
                check(block[1080:1082] == b'\x53\xef', 'ext4 signature')
            if output is not None:
                check(output.write(block) == len(block), 'short write')
    check(total == spec['size'] and not src.read(1), 'incomplete volume')
    print('Decoded and verified partition', spec['number'], total, flush=True)


def verify(folder):
    return verify_table(folder,hashlib.sha256(partition_plan.archived()).hexdigest())


def verify_table(folder,table_hash,progress=None,*,parts=None):
    parts=PARTS if parts is None else parts
    manifest = json.loads(unseal(folder/'volumes.dpapi'))
    check(manifest['table'] == table_hash, 'different GPT')
    specs = manifest['volumes']
    check([s['number'] for s in specs] == list(ORDER), 'coverage')
    for spec in specs:
        if progress:
            progress(f"正在解密并读回核验分区 {spec['number']}，请保持连接")
        check(spec['size'] == parts[spec['number']-1][1]*512, 'layout size')
        unpack(folder, spec, progress=progress)
    return manifest


def command():
    partition_plan.original()
    return sender(hashlib.sha256(partition_plan.archived()).hexdigest())


def sender(table_hash,measure=False,*,size=None):
    check(len(table_hash)==64 and all(c in '0123456789abcdef' for c in table_hash),'table fingerprint')
    probe = (HERE/'probes/partition-offline.py').read_text(encoding='utf8').split('if __name__')[0]
    if size is not None:
        check(type(size) is int and 0<size<1<<44 and size%4096==0 and
              probe.count('510740398080')==2,'enrolled disk capacity')
        probe=probe.replace('510740398080',str(size))
    body=SENDER
    if measure:
        # Run the exact same read-only pipeline. Return three counts, no disk contents.
        anchor='stream=sys.stdout.buffer'
        check(body.count(anchor)==1,'sender layout')
        body=body.replace(anchor,"""
class SizeOnly:
    def __init__(self):
        self.sizes=[]
        self.total=0
    def write(self,buf):
        self.total+=len(buf)
    def flush(self):
        self.sizes.append(self.total)
        self.total=0
stream=SizeOnly()
""")+'\nprint(json.dumps(stream.sizes))\n'
    code = probe+body
    compile(code, 'offline-backup', 'exec')
    cmd = ('grep -qw kirin_data_check /proc/cmdline && '+inspect_boot.SUDO+
           '-- /usr/bin/python3 -ISB -c '+shlex.quote(code)+' '+table_hash)
    check(len(cmd)<7600, 'command length')
    return cmd


def capture(ssh, cwd):
    check(sys.stdin.isatty(), 'terminal required')
    remote = command()
    check(ROOT.resolve() == ROOT and ROOT.is_relative_to(HERE/'references'), 'destination')
    ROOT.mkdir(exist_ok=True)
    table_hash=hashlib.sha256(partition_plan.archived()).hexdigest()
    plan_space(ROOT,table_hash,None,lambda cmd:measure_cli(ssh,cwd,cmd))
    folder = Path(tempfile.mkdtemp(dir=ROOT, prefix='offline-'))
    print('Private backup',folder.name,flush=True)
    return save_stream(ssh,cwd,remote,folder,table_hash)


def measure_cli(ssh,cwd,cmd):
    print('Measuring compressed size on the read-only L420 before transfer.',flush=True)
    pw=getpass.getpass('Maintenance sudo (hidden): ')
    return subprocess.check_output([*ssh,cmd],cwd=cwd,input=pw.encode()+b'\n',stderr=subprocess.DEVNULL)


def save_stream(ssh,cwd,remote,folder,table_hash,*,parts=None):
    pw = getpass.getpass('Maintenance sudo (hidden): ')
    with subprocess.Popen([*ssh,remote], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as p:
        try:
            p.stdin.write(pw.encode()+b'\n')
            p.stdin.close()
            del pw
            return store_stream(p.stdout,folder,table_hash,lambda:p.wait(timeout=60),parts=parts)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


def store_stream(src,folder,table_hash,status,progress=None,*,parts=None):
    parts=PARTS if parts is None else parts
    specs=[]
    for number in ORDER:
        spec = receive(src,folder,number,parts[number-1][1]*512,progress)
        specs.append(spec)
        seal(folder/f'{number}-complete.dpapi',json.dumps(spec).encode())
        print('Transfer complete',number,spec['compressed'],flush=True)
    check(src.read(1)==b'' and status()==0,'sender status')
    manifest = dict(table=table_hash, volumes=specs)
    seal(folder/'volumes.dpapi',json.dumps(manifest).encode())
    check(verify_table(folder,table_hash,progress,parts=parts)==manifest,'archive mismatch')
    seal(folder/'verified.dpapi',json.dumps(manifest).encode())
    print('All offline volume streams verified',flush=True)
