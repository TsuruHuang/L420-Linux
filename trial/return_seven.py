"""One specific 48 GiB layout. Used by the private maintenance helper and isolated lab only."""
import hashlib
import struct
import re
from zlib import crc32
from scripts.partition_plan import B, ENTRY, LINUX, HEADER, geometry, plan, require


def repair_checksums(out):
    out[6*B:10*B] = out[2*B:6*B]
    for base in (B, 10*B):
        struct.pack_into('<I',out,base+88,crc32(out[2*B:6*B]))
        struct.pack_into('<I',out,base+16,0)
        struct.pack_into('<I',out,base+16,crc32(out[base:base+HEADER.size]))
    return bytes(out)


def joined(before):
    count=510740398080//B
    old=geometry(before,count)
    require(len(old)==8 and [r[1] for r in old]==
            [n*2048 for n in (300,1536,25600,12288,377722,12288,8192,49152)],'unexpected split')
    off=2*B+7*128
    kind,_,_,last,attrs,label=ENTRY.unpack_from(before,off)
    require(kind==LINUX and not attrs and label=='KirinUbuntu'.encode('utf-16le').ljust(72,b'\0'),
            'unexpected partition 8')
    out=bytearray(before)
    out[off:off+128]=bytes(128)
    struct.pack_into('<Q',out,2*B+4*128+40,last)
    raw=repair_checksums(out)
    parts=geometry(raw,count)
    require(plan(raw,count,parts,48<<30)==old,'split does not round trip')
    return raw


def merge_script(dump,dev,old):
    require(dev in ('/dev/sdd','/dev/vda') and len(old)==8,'device')
    lines=dump.splitlines()
    for header in ('label: gpt','unit: sectors','sector-size: 4096','device: '+dev):
        require(lines.count(header)==1,'dump header')
    rows=[i for i,s in enumerate(lines) if s.startswith('/dev/')]
    require(len(rows)==8,'dump count')
    for n,i in enumerate(rows,1):
        m=re.fullmatch(re.escape(dev+str(n))+r'\s*:\s*start=\s*(\d+), size=\s*(\d+), type=(.+)',lines[i])
        require(m and [int(m[1])*8,int(m[2])*8]==old[n-1],'dump entry')
        if n==5:
            lines[i]=lines[i][:m.start(2)]+str((old[4][1]+old[7][1])//8)+lines[i][m.end(2):]
    del lines[rows[-1]]
    return ('\n'.join(lines)+'\n').encode()


def consolidate(commit):
    before=table()
    check(hashlib.sha256(before).hexdigest()==info['table'],'different GPT')
    expected=joined(before)
    old,new=geometry(before,blocks),geometry(expected,blocks)
    idle(old)
    filesystem(data,old[4][1],info['data_id'])
    filesystem(diskname+'8',old[7][1],info['volume'])
    check(call('debugfs','-R','cat /etc/kirin/partition-v1',diskname+'8')==b'jammy-independent-1\n','root marker')
    # This exact extent will be offered to the fresh installer again. Remove only
    # the verified retired ext4 signature, never signatures on the expanded Data.
    def signatures():
        return call('wipefs','--noheadings','--output','TYPE,OFFSET',diskname+'8').split()
    check(signatures()==[b'ext4',b'0x438'],'unexpected old volume signature')
    script=merge_script(call('sfdisk','--dump',diskname).decode(),diskname,old)
    try:
        call(*flags(diskname,True),stdin=script)
    finally:
        protect()
    idle(old)
    check(table()==before,'dry run')
    if not commit:
        return
    with write_access(8,old):
        check(table()==before and signatures()==[b'ext4',b'0x438'],'old volume changed')
        call('wipefs','--offset','0x438',diskname+'8')
        check(not signatures(),'retired signature')
    with write_access(0,old):
        check(table()==before,'table changed')
        call(*flags(diskname,False),stdin=script,limit=300)
    idle(new)
    after=table()
    check(geometry(after,blocks)==new and after[B+56:B+72]==before[B+56:B+72] and
          after[2*B:10*B]==expected[2*B:10*B],'protected entries changed')
    filesystem(data,old[4][1],info['data_id'])
    with write_access(5,new):
        check(table()==after,'different table before growth')
        call('e2fsck','-fp',str(data),limit=1800)
        call('resize2fs',str(data),str(new[4][1]//8),limit=7200)
    idle(new)
    filesystem(data,new[4][1],info['data_id'])
    check(table()==after and plan(after,blocks,new,48<<30)==old,'failure after growth')
    print('KIRIN-SEVEN-VERIFIED',flush=True)
