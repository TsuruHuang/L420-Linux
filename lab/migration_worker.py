"""Run the migration worker in a disposable ARM64 VM with synthetic boot files and no network."""
import base64
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
from unittest.mock import patch
import uuid

from lab import build, capacity, jammy_shape, migration, vm
from lab.build import check
from scripts import migration_control
from scripts.jammy_media import digest

SETUP = b"""
mount -t tmpfs -o mode=0755 tmpfs /run
/bin/busybox date -u -s @1767225600 >/dev/null
for i in 2 3 4 5 6 8; do
    mke2fs -q -b 4096 -t ext4 -m 5 -E lazy_itable_init=0,lazy_journal_init=0 /dev/vda$i
done
mount /dev/vda2 /host
mkdir /host/grub
echo original >/host/grub/custom.cfg
echo retained >/host/keep
umount /host
mount /dev/vda5 /host
mkdir -m 700 /host/root /host/Shared
/bin/busybox chown 1000:1000 /host/Shared
mkdir -p /host/root/.kirin-ubuntu-v1 /host/root/.kirin-jammy-ram /host/root/.kirin-jammy-home-v1/ubuntu
touch /host/root/.kirin-jammy-ram/jammy.squashfs
for n in system home; do
    p=/host/root/.kirin-ubuntu-v1/$n.img
    dd if=/dev/zero of="$p" bs=1M count=8 2>/dev/null
    mke2fs -q -t ext4 -E nodiscard,lazy_itable_init=0,lazy_journal_init=0 "$p"
done
dd if=/dev/urandom of=/host/Shared/test bs=1M count=24 2>/dev/null
sha256sum /host/Shared/test >/run/proof
stat -c %i /host/Shared >/run/inode
stat -c %i /host/root >/run/anchor
umount /host
mount /dev/vda6 /host
mkdir /host/backup
cd /host/backup
dd if=/dev/urandom of=system.dim bs=1M count=5 2>/dev/null
echo boot >boot.dim
/bin/busybox md5sum system.dim >system.md5
/bin/busybox md5sum boot.dim >boot.md5
cd /
umount /host
mount /dev/vda8 /host
mkdir -p /host/home/ubuntu /host/etc/kirin /host/usr/lib/systemd
/bin/busybox chown 1000:1000 /host/home/ubuntu
touch /host/usr/lib/systemd/systemd
echo jammy-independent-1 >/host/etc/kirin/partition-v1
echo "{\\"anchor\\":$(cat /run/anchor),\\"inode\\":$(cat /run/inode)}" >/host/etc/kirin/shared.json
chmod 600 /host/etc/kirin/shared.json
umount /host
for i in 2 3 4 5 6 8; do
    e2fsck -fn /dev/vda$i
done
blockdev --setro /dev/vda
for i in 1 2 3 4 5 6 7 8; do blockdev --setro /dev/vda$i; done
mount -t squashfs -o ro /dev/vdb /newroot
for dir in sys dev proc run; do mount --bind /$dir /newroot/$dir; done
cp /worker.py /run/worker.py
/bin/busybox chroot /newroot /usr/bin/python3 -ISBu /run/worker.py
test "$(blockdev --getro /dev/vda5)" = 1
mount -t ext4 -o ro,noload /dev/vda5 /host
sha256sum -c /run/proof
umount /host
echo MIGRATION-TEST-COMPLETE
poweroff -f
"""


def exercise(swap,old,new,first,last):
    def enc(buf):
        return base64.b64encode(buf).decode()
    before = {'parts':old,'boot':{'/keep':hashlib.sha256(b'retained\n').hexdigest()},
              'table':hashlib.sha256(first).hexdigest(),'shared':{'anchor':0,'swap':str(swap)}}
    sample={'before':b'original\n','interim':b'sample plus rescue\n','final':b'new\n','target':last,
            'kirin-recovery.gz':b'lab-rescue','kirin-partition-r1.gz':b'lab-updated'}
    page=bytearray(4096)
    page[1024:1036]=(1).to_bytes(4,'little')+(4095).to_bytes(4,'little')+bytes(4)
    page[1036:1052]=swap.bytes
    page[1052:1056]=b'SWAP'
    page[-10:]=b'SWAPSPACE2'
    sample['swap']=bytes(page)
    plan={'parts':new,'ids':{'shared_inode':0},'stock':{},'new_hash':hashlib.sha256(last).hexdigest(),
          'assets':{k:enc(buf) for k,buf in sample.items()}}
    # Replace only hardware conditions not represented by QEMU. No credentials or actual device configuration.
    src=migration_control.assemble(before,plan,True).decode().split("\nos.umask(0o077)\nos.chdir('/')")[0]
    src=src.replace('sdd','vda').replace('510740398080',str(vm.SIZE))
    src=src.replace('mounted(1) as efi','contextlib.nullcontext() as efi').replace('>16<<20','>65536')
    src=src.replace('job,between_verified_batches)','job,between_verified_batches,1<<20,4<<20)')
    src=src.replace('time.sleep(.5)','time.sleep(.1)')
    src=src.replace("_run('udevadm','settle','--timeout=30')",'pass')
    # The test kernel combines the parent and child RO bits, unlike the old
    # per-partition flags on the 5.4 target. Keep every sibling read-only.
    src=src.replace("        _run('blockdev','--setrw',device)", """
        if n:
            _run('blockdev','--setrw',disk_name)
            for node in disk_node.glob('vda[0-9]*'):
                _run('blockdev','--setro','/dev/'+node.name)
        _run('blockdev','--setrw',device)""")
    src=src.replace("for e in nodes if (e/'ro')","for e in (nodes[1:] if n else nodes) if (e/'ro')")
    src=src.replace("Path('/sys/power/resume').read_text().strip()", "'0:0'")
    src+="""
def power():
    ensure(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'guest')
    ensure('kirin_migration_lab' in Path('/proc/cmdline').read_text().split(),'lab only')
    ensure(len(Path('/proc/swaps').read_text().splitlines())==1,'guest swap')

power()
os.umask(0o077)
os.environ.clear()
os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C')
os.chdir('/')
for n in (2,3,4,5,6,8):
    with open('/dev/vda'+str(n),'rb') as f:
        ids[str(n)]=str(uuid.UUID(bytes=f.read(4096)[1128:1144]))
old_shared.update({k:int(Path('/run/'+k).read_text()) for k in ('inode','anchor')})
new_shared.update(old_shared)
launch()
"""
    check('/dev/sd' not in src and 'sdd' not in src and 'tempfile.TemporaryDirectory' in src,'guest source')
    compile(src,'synthetic-worker','exec')
    return src.encode(),bytes(page)


def run():
    media=jammy_shape.MEDIA
    check(media.resolve()==media and media.is_relative_to(build.CACHE.parent)
          and (media.stat().st_size,digest(media))==jammy_shape.PIN,'pinned Jammy guest')
    with patch.dict(capacity.CASES, {'full-test':migration.TARGET}):
        old,new=[capacity.layout(p) for p in (capacity.START,migration.TARGET)]
        first,last=[capacity.headers(p) for p in (capacity.START,migration.TARGET)]
    swap=uuid.uuid4()
    code,page=exercise(swap,old,new,first,last)
    init=capacity.PRE.replace(b'test ! -e /dev/vdb',b'test "$(blockdev --getro /dev/vdb)" = 1')
    c=build.Cpio()
    setup=SETUP.replace(b'echo "{',b'echo "{\\"swap\\":\\"'+str(swap).encode()+b'\\",')
    c.add('migration',init+setup)
    c.add('worker.py',code)
    c.add('TRAILER!!!',mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='move-worker-') as temp:
        folder=Path(temp)
        check(folder.resolve().parent==build.CACHE.resolve(),'fixture location')
        disk=folder/'fixture.raw'
        vm.create_disk(disk)
        vm.fixture(disk,folder)
        with disk.open('r+b') as f:
            f.write(first[:6*4096])
            f.seek(old[6][0]*512)
            f.write(page)
            f.seek(-5*4096,2)
            f.write(first[6*4096:])
        (folder/'test.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
        args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max',
              '-smp','2','-m','1536','-display','none','-no-user-config','-nodefaults',
              '-nic','none','-monitor','none','-serial','stdio','-no-reboot',
              '-kernel',build.CACHE/'generic.kernel','-initrd','test.cpio','-append',
              'console=ttyAMA0 panic=1 loglevel=4 noresume kirin_split_lab kirin_capacity_lab kirin_migration_lab rdinit=/migration',
              '-drive',f'file={media},format=raw,if=none,id=tools,readonly=on','-device','virtio-blk-device,drive=tools',
              '-drive','file=fixture.raw,format=raw,if=none,id=lab',
              '-device','virtio-blk-device,drive=lab,logical_block_size=4096,physical_block_size=4096']
        res=subprocess.run(args,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT,timeout=240)
        check(not res.returncode and b'MIGRATION-TEST-COMPLETE' in res.stdout and
              b'KIRIN migration verified' in res.stdout and b'Kernel panic' not in res.stdout,
              res.stdout.split(b'Kernel panic')[0][-1200:])
        vm.fixture(disk,folder)
        with disk.open('rb') as f:
            head=f.read(6*4096)
            f.seek(-5*4096,2)
            check(head+f.read(5*4096)==last,'readback GPT')
            for n in (4,5,6,8):
                f.seek(new[n-1][0]*512+1028)
                blocks,reserved=struct.unpack('<II',f.read(8))
                check(blocks==new[n-1][1]//8 and reserved==blocks*(1 if n==5 else 5)//100,'reserve')
        print('ARM64 Jammy worker, GPT rescan, reserve, enrollment, recovery samples and Shared passed.')


if __name__=='__main__':
    run()
