"""Compute proposed boundaries, boot layers and private Shared configuration in memory."""
import gzip
import hashlib
import io
import json
import stat
import struct
import tarfile
from zlib import crc32

from lab.build import Cpio, check
from scripts import migration_backup as mb, partition_plan as gpt
from scripts.boot_archive import members
from trial.workstation_build import tar_bytes

BLOCKS = 510740398080//4096
OLD = (300,1536,25600,25600,299899,19456,16383,98304)
FULL = (300,1536,25600,12288,377722,12288,8192,49152)
LIMITED = (300,1536,25600,25600,349051,19456,16383,49152)
ORDER = (1,2,3,4,5,8,6,7)
LAYERS = ('partition','daily8','station8','check8')


def layout(sizes):
    check(sizes in (OLD,FULL,LIMITED), 'profile')
    start = 1
    parts = [None]*8
    for n in ORDER:
        parts[n-1] = [start*2048,sizes[n-1]*2048]
        start += sizes[n-1]
    check(start == 487079, 'end')
    return parts


def proposed(table, sizes):
    check(sizes in (FULL,LIMITED) and gpt.geometry(table,BLOCKS)==layout(OLD), 'preimage')
    b = gpt.B
    out = bytearray(table)
    for i,(start,length) in enumerate(layout(sizes)):
        struct.pack_into('<QQ',out,2*b+i*gpt.ENTRY.size+32,start//8,(start+length)//8-1)
    out[6*b:10*b] = out[2*b:6*b]
    for offset in (b,10*b):
        struct.pack_into('<I',out,offset+88,crc32(out[2*b:6*b]))
        struct.pack_into('<I',out,offset+16,0)
        struct.pack_into('<I',out,offset+16,crc32(out[offset:offset+gpt.HEADER.size]))
    check(gpt.geometry(out,BLOCKS)==layout(sizes) and table[:b]==out[:b], 'target')
    return bytes(out)


def retarget(blob,parts):
    files = members(blob)[1]
    check(len(files)==2 and all(stat.S_ISREG(v[0]) for v in files.values()),'layer shape')
    tarname, = [k for k in files if k.endswith('.tar')]
    raw = files[tarname][1]
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as t:
        items = {p.name:(p.mode,t.extractfile(p).read()) for p in t if p.isfile()}
    check(tar_bytes(items)==raw, 'previous tar layout')
    key, = [k for k in items if k in ('etc/kirin/home.json','etc/kirin/preview.json')]
    mode,src = items[key]
    cfg = json.loads(src)
    check(cfg['parts']==layout(OLD) and cfg['disk']=='sdd' and mode==0o600,'old config')
    cfg['parts'] = parts
    items[key] = (mode,json.dumps(cfg,sort_keys=True).encode())
    files[tarname] = (files[tarname][0],tar_bytes(items))
    c = Cpio()
    for name,(mode,content) in files.items():
        c.add(name,content,mode)
    c.add('TRAILER!!!',mode=0)
    data = gzip.compress(c.raw,mtime=0)
    check(members(data)[1]==files,'layer readback')
    return data


def plan(sizes):
    expected,table = mb.enrollment()
    after = proposed(table,sizes)
    parts = layout(sizes)
    folder, = [p.parent for p in mb.archive.ROOT.glob('offline-*/gpt-eight.dpapi')]
    def read(name):
        return mb.archive.unseal(folder/(name+'.dpapi'))
    menu = read('final-v2')
    check(mb.ib.sha(menu)==expected['boot']['/grub/custom.cfg'],'menu digest')
    recovery = read('kirin-recovery.gz')
    restore = read('interim').rsplit(b'menuentry ',1)[1]
    check(b'kirin_recovery' in restore and b'/kirin-recovery.gz' in restore,'recovery entry')
    interim = menu + b'\nmenuentry '+restore
    assets = {}
    for tag in LAYERS:
        old = 'kirin-'+tag+'.gz'
        new = 'kirin-'+tag+'-r1.gz'
        src = read(old)
        check(mb.ib.sha(src)==expected['boot']['/'+old] and menu.count(old.encode())==1,'layer digest')
        assets[new] = retarget(src,parts)
        menu = menu.replace(old.encode(),new.encode())
    for raw,n in [(interim,5),(menu,4)]:
        check(len(raw)<8192 and raw.count(b'menuentry ')==raw.count(b' noresume ')==n
              and b'resume=' not in raw,'boot menu')
    shared = dict(expected['shared'],parts=parts,table=hashlib.sha256(after).hexdigest())
    return dict(table=after,assets=assets,interim=interim,menu=menu,recovery=recovery,shared=shared)


if __name__=='__main__':
    for profile in (FULL,LIMITED):
        result = plan(profile)
        print('Data MiB',profile[4], 'boot layers',len(result['assets']), 'GPT and Shared ready in memory')
