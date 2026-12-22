"""Manufacture an empty ext4 file on Windows. Never attach a real device or a test disk."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import uuid
import zlib

from lab import build, noble_check
from lab.build import check
from scripts.jammy_disk_check import CACHE

CAPACITY = 32 << 30
CHUNK = 65536
INIT = b"""#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo BUILD-FAILED; /bin/busybox poweroff -f' EXIT
grep -qw jammy_empty_build /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
test "$(ls /dev/vd*)" = /dev/vda
test "$(blockdev --getsize64 /dev/vda)" = 34359738368
test "$(head -c 36 /dev/vda)" = @TOKEN@
dd if=/dev/zero of=/dev/vda bs=4096 count=1 conv=notrunc
mke2fs -q -t ext4 -b 4096 -m 1 -U @UUID@ -O ^metadata_csum_seed,^orphan_file -E nodiscard,lazy_itable_init=0,lazy_journal_init=0 /dev/vda
sync
e2fsck -fn /dev/vda
mount -t ext4 -o ro,noload,nodev,nosuid,noexec /dev/vda /host
test "$(ls -A /host)" = lost+found
test -z "$(ls -A /host/lost+found)"
umount /host
echo EMPTY-CLEAN
trap - EXIT
/bin/busybox poweroff -f
"""


def bundle(f):
    h=sha256()
    comp=zlib.compressobj(6)
    data=bytearray()
    zero=bytes(CHUNK)
    for i in range(CAPACITY//CHUNK):
        block=f.read(CHUNK)
        check(len(block)==CHUNK,'short file')
        h.update(block)
        if block!=zero:
            data.extend(comp.compress(i.to_bytes(4,'big')+block))
    check(not f.read(1),'wrong size')
    data.extend(comp.flush())
    return h.hexdigest(),bytes(data)


def create():
    noble_check.verified_assets()
    CACHE.mkdir(exist_ok=True)
    check(not (CACHE/'blank.json').exists() and not (CACHE/'blank.z').exists(),'already built')
    folder=Path(tempfile.mkdtemp(dir=CACHE,prefix='build-'))
    check(folder.resolve().parent==CACHE.resolve(),'output')
    token=str(uuid.uuid4()).encode()
    volume=str(uuid.uuid4())
    disk=folder/'empty.raw'
    with disk.open('xb') as f:
        f.write(token)
        f.truncate(CAPACITY)
    c=build.Cpio()
    c.add('create',INIT.replace(b'@TOKEN@',token).replace(b'@UUID@',volume.encode()))
    c.add('TRAILER!!!',mode=0)
    (folder/'lab.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
    cmd=noble_check.command(False,True,True)
    check(cmd.count('-drive')==1 and cmd[cmd.index('-nic')+1]=='none' and '-netdev' not in cmd,'devices')
    cmd[cmd.index('-drive')+1]='file=empty.raw,if=none,format=raw,id=target'
    cmd[cmd.index('-append')+1]='console=ttyAMA0 loglevel=4 noresume jammy_empty_build rdinit=/create'
    subprocess.run(cmd,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,check=True,timeout=450)
    check(b'EMPTY-CLEAN' in (folder/'console.log').read_bytes(),'empty file check')
    print('Empty filesystem clean, verifying output...',flush=True)
    with disk.open('rb') as f:
        head=f.read(CHUNK)
        check(head[:1024]==bytes(1024) and head[1128:1144]==uuid.UUID(volume).bytes,'header')
        f.seek(0)
        digest,payload=bundle(f)
    check(len(payload)<8<<20,'unexpected content')
    with (CACHE/'blank.z').open('xb') as f:
        f.write(payload)
    with (CACHE/'blank.json').open('x') as f:
        json.dump(dict(volume=volume,capacity=CAPACITY,digest=digest,packed=sha256(payload).hexdigest()),f)
    print('Ready',len(payload))


if __name__=='__main__':
    create()
