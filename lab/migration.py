"""Rehearse the migration on a disposable 408 MiB ARM64 test fixture only."""
import hashlib
import io
import os
import shutil
import struct
from unittest.mock import patch

import zstandard

from lab import capacity as sim, vm
from lab.build import check
from scripts import partition_backup as archive
from trial.migration_copy import moves, swapped_header, transfer

TARGET = (2,2,25,12,297,12,8,48)
ORIGINAL_PHASE = sim.phase
ORIGINAL_PROTECTED = sim.protected


def roundtrip():
    """Save before shrinking. Rebuild the old layout in an isolated second file."""
    manifest=[]
    def protect(file,folder,sizes):
        digest=ORIGINAL_PROTECTED(file,folder,sizes)
        if sizes!=TARGET:
            return digest
        vm.fixture(file,folder)
        original=sim.layout(sim.START)
        if not manifest:
            manifest.append(sim.headers(sim.START))
            with file.open('rb') as src:
                for n in (4,5,8,6,7):
                    offset,width=(v*512 for v in original[n-1])
                    if n==7:width=4096
                    src.seek(offset)
                    compressor=zstandard.ZstdCompressor(write_checksum=True).compressobj()
                    wire=io.BytesIO()
                    h=hashlib.sha256()
                    raw=hashlib.sha256()
                    pending=bytearray()
                    for pos in range(0,width,4<<20):
                        buf=src.read(min(4<<20,width-pos))
                        raw.update(buf)
                        pending.extend(compressor.compress(buf))
                        last=pos+(4<<20)>=width
                        if last:
                            pending.extend(compressor.flush())
                        while len(pending)>=archive.CHUNK or (last and pending):
                            piece=bytes(pending[:archive.CHUNK])
                            del pending[:len(piece)]
                            wire.write(struct.pack('>I',len(piece))+piece)
                            h.update(piece)
                    wire.write(bytes(4)+h.digest())
                    wire.seek(0)
                    manifest.append((offset,archive.receive(wire,folder,n,width),raw.digest()))
        else:
            restored=folder/'restored.raw'
            with file.open('rb') as src,restored.open('xb') as out:
                shutil.copyfileobj(src,out)
            vm.fixture(restored,folder)
            with restored.open('r+b') as out:
                for offset,spec,_ in manifest[1:]:
                    out.seek(offset)
                    archive.unpack(folder,spec,out)
                gpt=sim.headers(sim.START)
                out.seek(-5*4096,2)
                out.write(gpt[6*4096:])
                out.seek(0)
                out.write(gpt[:6*4096])
            vm.fixture(restored,folder)
            with restored.open('rb') as ref:
                head=ref.read(6*4096)
                ref.seek(-5*4096,2)
                check(head+ref.read(5*4096)==manifest[0],'rollback GPT')
                for offset,spec,original_digest in manifest[1:]:
                    ref.seek(offset)
                    remaining=spec['size']
                    h=hashlib.sha256()
                    while remaining:
                        buf=ref.read(min(4<<20,remaining))
                        check(buf,'short fixture')
                        remaining-=len(buf)
                        h.update(buf)
                    check(h.digest()==original_digest,'rollback content')
            # The rest of the former swap area is deliberately not part of an archive.
            print('Rollback verified: four filesystems, inactive swap header and previous GPT.', flush=True)
        return digest
    return protect


def stage(sizes, step):
    script = ORIGINAL_PHASE(sizes,step)
    if sizes != TARGET:
        return script
    if step == 'seed':
        # Small ext4 fixtures need a higher fraction of their space for metadata.
        return script.replace(b'6:8',b'6:5')
    if step == 'check':
        check(script.count(sim.swap_cycle(8))==1, 'one swap check')
        script = script.replace(sim.swap_cycle(8),b"""
test "$(blkid -p -s UUID -o value /dev/vda7)" = """+str(sim.SWAP_ID).encode()+b"""
swapon /dev/vda7
test "$(awk '$1=="/dev/vda7" {print $3}' /proc/swaps)" = 8188
swapoff /dev/vda7
""")
        script += b"""
tune2fs -r 760 /dev/vda5
tune2fs -r 614 /dev/vda8
e2fsck -fn /dev/vda5
e2fsck -fn /dev/vda8
"""
    return script


def relocate(path,folder,sizes):
    vm.fixture(path,folder)
    check(sizes==TARGET,'unexpected profile')
    old,new = sim.layout(sim.START),sim.layout(TARGET)
    before = vm.disk_hash(path)
    copy = folder/'rollback.raw'
    with path.open('rb') as f,copy.open('xb') as backup:
        shutil.copyfileobj(f,backup)
    vm.fixture(copy,folder)
    check(vm.disk_hash(copy)==before,'fixture copy')
    with path.open('r+b',buffering=0) as f:
        def read(pos,n):
            f.seek(pos)
            return f.read(n)

        def write(pos,data):
            f.seek(pos)
            return f.write(data)

        def barrier():
            os.fsync(f.fileno())

        check(read(0,6*4096)+read(vm.SIZE-5*4096,5*4096)==sim.headers(sim.START),'source GPT')
        for n in (4,6,8):
            a=old[n-1][0]*512
            sb=read(a+1024,1024)
            check(sb[56:60]==b'\x53\xef\x01\0' and struct.unpack_from('<I',sb,4)[0]*8==new[n-1][1],
                  'unverified shrink')
        jobs = moves(old,new)
        check([j[0] for j in jobs]==[6,8,5],'move order')
        # The new recovery area covers the start of the old swap partition.
        page = read(old[6][0]*512,4096)
        revised = swapped_header(page,old[6][1]*512,new[6][1]*512)
        for job in jobs:
            n,a,b,count = job
            digest = transfer(read,write,barrier,job,lambda *_:None,1<<20,4<<20)
            verify=hashlib.sha256()
            for k in range(0,count,1<<20):
                verify.update(read(b+k,1<<20))
            check(digest==verify.hexdigest(),'full destination')
        # Reuse the identity and label. The source is a synthetic inactive swap area.
        check(write(new[6][0]*512,revised)==4096,'header')
        gpt=sim.headers(TARGET)
        check(write(vm.SIZE-5*4096,gpt[6*4096:])==5*4096,'backup GPT')
        barrier()
        check(write(4096,gpt[4096:6*4096])==5*4096,'primary GPT')
        barrier()
    vm.fixture(path,folder)
    check(vm.disk_hash(copy)==before,'old fixture changed')


def run():
    with patch.multiple(sim,CASES={'reserve':sim.START,'migration':TARGET},phase=stage,
                        relocate=relocate,protected=roundtrip()):
        sim.run()


if __name__=='__main__':
    run()
