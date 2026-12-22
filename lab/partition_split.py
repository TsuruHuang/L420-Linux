"""Offline ARM64 rehearsal on a disposable 4Kn GPT. Takes no disk arguments."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import uuid
from zlib import crc32

from lab import build, vm, jammy_shape
from scripts.jammy_media import digest as file_digest
from trial import split_build
from trial.system_build import replace
from lab.build import check
from scripts.partition_plan import B, MIB, HEADER, ENTRY, geometry, plan

BLOCKS = vm.SIZE//B
ORIGINAL = [[s*2048, n*2048] for _, s, n in vm.PARTS]
SMALL = 96*MIB


def synthetic(parts):
    check(parts in (ORIGINAL, ORIGINAL[:4]+[[9*2048, 288*2048]]+ORIGINAL[5:]+[[297*2048, 96*2048]]),
          'not a lab layout')
    buf = bytearray(11*B)
    struct.pack_into('<B3sB3sII', buf, 446, 0, bytes(3), 238, b'\xff'*3, 1, BLOCKS-1)
    buf[510:512] = b'\x55\xaa'
    for i, (start, size) in enumerate(parts):
        name = vm.PARTS[i][0] if i < 7 else 'Ubuntu'
        kind = uuid.UUID(vm.TYPES.get(name, vm.TYPES['data'])).bytes_le
        ENTRY.pack_into(buf, 2*B+128*i, kind, vm.guid(name), start//8, (start+size)//8-1,
                        int(i == 5), name.encode('utf-16-le'))
    buf[6*B:10*B] = buf[2*B:6*B]
    for offset, here, other, table in ((B, 1, BLOCKS-1, 2), (10*B, BLOCKS-1, 1, BLOCKS-5)):
        HEADER.pack_into(buf, offset, b'EFI PART', 65536, HEADER.size, 0, 0, here, other,
                         6, BLOCKS-6, vm.guid('disk'), table, 128, 128, crc32(buf[2*B:6*B]))
        struct.pack_into('<I', buf, offset+16, crc32(buf[offset:offset+HEADER.size]))
    return bytes(buf)


INIT = b"""#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
grep -qw kirin_split_lab /proc/cmdline
grep -q 'linux,dummy-virt' /proc/device-tree/compatible
test "$(blockdev --getsize64 /dev/vda)" = 427819008
test "$(blockdev --getss /dev/vda)" = 4096
test "$(dd if=/dev/vda bs=4096 skip=8 count=1 2>/dev/null | head -c16)" = KIRIN-LAB-GPT-01
test ! -e /dev/vdb
test "$(cat /sys/class/block/vda6/start)" = 804864
test "$(cat /sys/class/block/vda7/start)" = 808960
"""

READ = b"""
e2fsck -fn /dev/vda5
mount -t ext4 -o ro,noload /dev/vda5 /host
(cd /host && sha256sum -c proof)
umount /host
"""
PHASES = {
    'seed': b"""
test ! -e /dev/vda8
test "$(blockdev --getsize64 /dev/vda5)" = 402653184
mke2fs -q -t ext4 -b 4096 -m 1 -E lazy_itable_init=0,lazy_journal_init=0 /dev/vda5
mount -t ext4 /dev/vda5 /host
cd /host
mkdir -m 700 root
fallocate -l 300M padding
dd if=/dev/urandom of=root/sample bs=1M count=4
sha256sum root/sample >proof
rm padding
cd /
umount /host
e2fsck -fn /dev/vda5
resize2fs -P /dev/vda5
""",
    'shrink': b"""
test ! -e /dev/vda8
test "$(blockdev --getsize64 /dev/vda5)" = 402653184
e2fsck -fp /dev/vda5
resize2fs /dev/vda5 73728
dumpe2fs -h /dev/vda5 | grep -E '^Block count: +73728$'
""" + READ,
    'split': b"""
test "$(blockdev --getsize64 /dev/vda5)" = 301989888
test "$(blockdev --getsize64 /dev/vda8)" = 100663296
test "$(cat /sys/class/block/vda8/start)" = 608256
""" + READ + b"""
mke2fs -q -t ext4 -b 4096 -m 1 /dev/vda8
mount -t ext4 /dev/vda8 /newroot
echo separate >/newroot/test
mkdir -p /newroot/dev /newroot/sys /newroot/proc /newroot/run /newroot/usr/lib/systemd /newroot/etc/kirin
echo jammy-independent-1 >/newroot/etc/kirin/partition-v1
touch /newroot/usr/lib/systemd/systemd
umount /newroot
e2fsck -fn /dev/vda8
""",
    'readback': READ + b"""
mount -t ext4 -o ro,noload /dev/vda8 /newroot
grep -qx separate /newroot/test
umount /newroot
""",
    'restore': b"""
test ! -e /dev/vda8
test "$(blockdev --getsize64 /dev/vda5)" = 402653184
dumpe2fs -h /dev/vda5 | grep -E '^Block count: +98304$'
""" + READ,
}


def assets():
    root = build.LAB.parent/'evidence'
    expected = json.loads((root/'phase2.json').read_text())['payloads']
    base = build.inputs.REF/build.inputs.BASE
    expected.update(json.loads((root/'inputs.json').read_text())['verified_file'])
    for path in (base, build.CACHE/'generic.kernel', build.CACHE/'generic.cpio'):
        check(hashlib.sha256(path.read_bytes()).hexdigest() == expected[path.name], 'asset')
    with tarfile.open(base) as src:
        return build.get(src, 'usr/sbin/resize2fs')


def early_root(folder, disk, parts):
    """Stop at the boundary where PID 1 normally launches the installed desktop."""
    vm.fixture(disk,folder)
    swap=vm.guid('swap-test')
    with disk.open('r+b') as f:
        f.seek(vm.SWAP_START+1036)
        f.write(swap)
        f.seek(vm.SWAP_START+4086)
        f.write(b'SWAPSPACE2')
        f.seek(parts[7][0]*512+1128)
        volume=str(uuid.UUID(bytes=f.read(16)))
    cfg=dict(parts=parts,disk='vda',bytes=1,sha256='0'*64,anchor=1,volume=volume,
             data=str(uuid.UUID(bytes=vm.guid('data'))),swap=str(uuid.UUID(bytes=swap)))
    base=split_build.daily.old.ram.native.system.home.base()
    entry,files=split_build.root_parts(cfg,base)
    key=split_build.daily.KEY
    src=files[key][1]
    src=replace(src,b'    radio()\n',b"    check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'lab')\n")
    src=replace(src,b'    enter()\n',b"""    check(cmd('findmnt','-nro','SOURCE','-M',str(root))=='/dev/vda8','root source')
    check(not any('/dev/vda5' in line for line in Path('/proc/mounts').read_text().splitlines()),'Data mounted')
    check(all(Path('/sys/class/block/vda'+str(i)+'/ro').read_text().strip()=='1' for i in range(1,8)), 'unprotected')
    cmd('umount',str(root))
    os.sync()
    print('EARLY-ROOT-PASS',flush=True)
    libc.reboot(0x4321fedc)
""")
    files[key]=(0o600,src)
    cmd=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
         '-m','3072','-display','none','-no-user-config','-nodefaults','-nic','none',
         '-monitor','none','-serial','stdio','-no-reboot','-kernel',build.CACHE/'generic.kernel',
         '-initrd','early.cpio','-append','console=ttyAMA0 loglevel=4 '+split_build.FLAGS,
         '-drive','file=target.raw,format=raw,if=none,id=lab',
         '-device','virtio-blk-device,drive=lab,logical_block_size=4096,physical_block_size=4096,discard=off,write-zeroes=off']
    (folder/'early.cpio').write_bytes(base+split_build.maintenance.pack(entry,files))
    p=subprocess.run(cmd,cwd=folder,input=b'\n',capture_output=True,timeout=120)
    check(p.returncode==0 and b'EARLY-ROOT-PASS' in p.stdout and b'Kernel panic' not in p.stdout,
          p.stdout[-600:])
    print('4Kn early root guard passed',flush=True)
    with disk.open('r+b') as f:
        f.seek(vm.SWAP_START+1036)
        f.write(bytes(16))
        f.seek(vm.SWAP_START+4086)
        f.write(b'S1SUSPEND\0')


def run(*, live_tool=False):
    tool = assets()
    table = synthetic(ORIGINAL)
    after = plan(table, BLOCKS, ORIGINAL, SMALL)
    changed = synthetic(after)
    check(geometry(changed, BLOCKS) == after, 'split geometry')
    if live_tool:
        media=jammy_shape.MEDIA
        check(media.resolve()==media and media.is_relative_to(build.CACHE.parent) and
              (media.stat().st_size,file_digest(media))==jammy_shape.PIN,'Jammy tools')
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='split-') as temp:
        folder = Path(temp)
        check(folder.resolve().parent == build.CACHE.resolve(), 'outside workspace')
        disk = folder/'target.raw'
        vm.create_disk(disk)
        vm.fixture(disk, folder)

        def apply(new):
            vm.fixture(disk, folder)
            check(new in (table, changed), 'synthetic only')
            with disk.open('r+b') as f:
                f.write(new[:6*B])
                f.seek(-5*B, 2)
                f.write(new[6*B:])

        def protected():
            with disk.open('rb') as f:
                f.seek(6*B)
                h = hashlib.sha256(f.read(9*MIB-6*B))
                f.seek(393*MIB)
                h.update(f.read(15*MIB-5*B))
                return h.digest()

        def guest(phase):
            vm.fixture(disk, folder)
            c = build.Cpio()
            c.add('sbin/resize2fs', tool)
            if phase=='table':
                script = (build.LAB.parent/'trial/split_table.py').read_bytes().replace(b'\r\n',b'\n')
                script += b"""
import subprocess as sp
disk='/dev/vda'
for slot in range(1,8):
    sp.run(['blockdev','--setro',disk+str(slot)],check=True)
dump=sp.check_output(['sfdisk','--dump',disk]).decode()
""" + f"data=request(dump,disk,{ORIGINAL!r},{after!r},'{uuid.UUID(bytes_le=vm.guid('Ubuntu'))}')\n".encode()
                script += b"""
for preview in (True,False):
    sp.run(flags(disk,preview),input=data,check=True)
"""
                c.add('table.py',script)
                body = INIT.replace(b'test ! -e /dev/vdb',b'test "$(blockdev --getro /dev/vdb)" = 1')+b"""
mount -t squashfs -o ro /dev/vdb /newroot
for dir in sys dev proc run; do mount --bind /$dir /newroot/$dir; done
cp /table.py /run/table.py
/bin/busybox chroot /newroot /usr/bin/python3 -ISB /run/table.py
test "$(blockdev --getsize64 /dev/vda8)" = 100663296
"""
                body=body.replace(b'grep -qw kirin_split_lab',b'set -x\ncat /proc/partitions\ngrep -qw kirin_split_lab')
            else:
                body = INIT+PHASES[phase]
            c.add('split', body+b'\nsync\necho SPLIT-PASS\npoweroff -f\n')
            c.add('TRAILER!!!', mode=0)
            (folder/'ram.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
            cmd = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
                   '-smp', '2', '-m', '1024', '-display', 'none', '-no-user-config', '-nodefaults',
                   '-nic', 'none', '-monitor', 'none', '-serial', 'stdio', '-no-reboot',
                   '-kernel', build.CACHE/'generic.kernel', '-initrd', 'ram.cpio',
                   '-append', 'console=ttyAMA0 panic=1 loglevel=4 noresume kirin_split_lab rdinit=/split',
                   '-drive', 'file=target.raw,format=raw,if=none,id=lab',
                   '-device', 'virtio-blk-device,drive=lab,logical_block_size=4096,physical_block_size=4096,discard=off,write-zeroes=off']
            if phase=='table':
                cmd[-4:-4] = ['-drive',f'file={media},format=raw,if=none,id=tools,readonly=on',
                        '-device','virtio-blk-device,drive=tools']
            result = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=120)
            check(not result.returncode and b'SPLIT-PASS' in result.stdout and b'Kernel panic' not in result.stdout,
                  result.stdout.split(b'Kernel panic')[0][-1400:])
            check(protected() == outside, 'protected bytes changed')
            print('4Kn', phase, 'passed', flush=True)

        apply(table)
        outside = protected()
        guest('seed')
        before = vm.disk_hash(disk)
        saved = folder/'data.copy'
        with disk.open('rb') as f, saved.open('xb') as out:
            f.seek(9*MIB)
            for _ in range(384):
                out.write(f.read(MIB))
        guest('shrink')
        if live_tool:
            guest('table')
            with disk.open('rb') as stream:
                front=stream.read(6*B)
                stream.seek(-5*B,2)
                parsed=front+stream.read(5*B)
            check(geometry(parsed,BLOCKS)==after and parsed[2*B:2*B+7*128]==changed[2*B:2*B+7*128]
                  and parsed[2*B+7*128:2*B+7*128+56]==changed[2*B+7*128:2*B+7*128+56]
                  and parsed[2*B+7*128+56:2*B+8*128]=='KirinUbuntu'.encode('utf-16-le').ljust(72,b'\0'),
                  'partition attributes')
        else:
            apply(changed)
        guest('split')
        if live_tool:
            early_root(folder,disk,after)
        guest('readback')
        vm.fixture(disk, folder)
        with disk.open('r+b') as f, saved.open('rb') as src:
            f.seek(9*MIB)
            for _ in range(384):
                f.write(src.read(MIB))
        apply(table)
        check(vm.disk_hash(disk) == before, 'rollback byte mismatch')
        guest('restore')
        check(vm.disk_hash(disk) == before, 'read-only restore check changed fixture')


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jammy-tools',action='store_true')
    run(live_tool=parser.parse_args().jammy_tools)
