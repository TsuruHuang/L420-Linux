"""Full-size sparse factory disk, no NIC, no host disks, no installer command-line targets."""
import argparse
import json
from pathlib import Path
import stat
import subprocess
import tempfile
import uuid
from lab import build, factory_jammy, oem_compat as sim
from lab.build import check
from trial import factory_boot as boot
from trial.system_build import replace
from probes.factory_readiness import reference
from scripts import factory_kit as kit, kirin_packages as pkg, partition_plan as gpt

INIT=b"""#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo FACTORY-FAILED; poweroff -f' EXIT
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
test "$(blockdev --getss /dev/vda)" = 4096
test "$(blockdev --getsize64 /dev/vda)" = 510740398080
test "$(dd if=/dev/vda bs=4096 skip=8 count=1 2>/dev/null | head -c20)" = KIRIN-FUNCTIONAL-LAB
if grep -qw factory_lab_create /proc/cmdline; then
    test ! -e /dev/vda8
    test "$(blockdev --getro /dev/vdb)" = 1
    mount -t squashfs -o ro /dev/vdb /lower
    mount --bind /lower /lower/mnt
    for d in sys proc dev; do mount --bind /$d /lower/$d; done
    mount -t tmpfs tmpfs /lower/run
    tar -xf /kit.tar -C /lower/run
    /bin/busybox chroot /lower /usr/bin/python3 -ISBu /run/start.py
    umount /lower/run
    for d in sys proc dev mnt; do umount /lower/$d; done
    umount /lower
else
    grep -qw factory_lab_verify /proc/cmdline
    test ! -e /dev/vdb
    test "$(blockdev --getro /dev/vda)" = 1
fi
e2fsck -fn /dev/vda5
mount -t ext4 -o ro,noload /dev/vda5 /newroot
grep -qx preserved /newroot/original
umount /newroot
e2fsck -fn /dev/vda8
if grep -qw factory_lab_create /proc/cmdline; then
    mount -t ext4 /dev/vda8 /newroot
    test -f /newroot/etc/kirin/desktop-pending
    for d in dev proc sys; do mount --bind /$d /newroot/$d; done
    /bin/busybox chroot /newroot /bin/sh /usr/local/lib/kirin/finish-desktop
    test ! -e /newroot/etc/kirin/desktop-pending
    for d in dev proc sys; do umount /newroot/$d; done
    umount /newroot
    e2fsck -fn /dev/vda8
fi
mount -t ext4 -o ro,noload /dev/vda8 /newroot
test -x /newroot/usr/bin/gnome-shell
test -x /newroot/usr/local/bin/kcheck
test "$(readlink /newroot/etc/systemd/system/user@1000.service.wants/kirin-speakers.service)" = /etc/systemd/system/kirin-speakers.service
test ! -e /newroot/usr/local/bin/kmaint
for d in dev proc sys; do mount --bind /$d /newroot/$d; done
mount -t tmpfs tmpfs /newroot/run
tar -xf /kit.tar -C /newroot/run
/bin/busybox chroot /newroot /usr/bin/python3 -ISBu /run/profile.py verify
umount /newroot/run
for d in dev proc sys; do umount /newroot/$d; done
umount /newroot
echo FACTORY-VERIFIED
trap - EXIT
exec poweroff -f
"""

MOCK=b"""
check=require
def call(*args, stdin=None, limit=120):
    return subprocess.run(args,input=stdin or b'',capture_output=True,timeout=limit,check=True).stdout
blocks=info['size']//B
diskname='/dev/vda'
data=Path('/dev/vda5')
kit=Path('/run')
source=Path('/mnt')
target=kit/'target'
target.mkdir()
def protect():
    # The disposable guest has no udev. Require kernel geometry to settle.
    check(diskname=='/dev/vda' and 'factory_lab_create' in Path('/proc/cmdline').read_text().split(),'lab only')
    idle(geometry(table(),blocks))
def idle(parts):
    check(geometry(table(),blocks)==parts and len(list(Path('/sys/class/block').glob('vda[0-9]*')))==len(parts),'partitions')
    for n,(start,size) in enumerate(parts,1):
        d=Path('/sys/class/block/vda'+str(n))
        check([int((d/k).read_text()) for k in ('start','size')]==[start,size],'geometry')
@contextlib.contextmanager
def write_access(slot,parts):
    idle(parts)
    check(slot in (0,5,8),'slot')
    yield
    os.sync()
check('factory_lab_create' in Path('/proc/cmdline').read_text().split()
      and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
      and hashlib.sha256(table()).hexdigest()==info['table'],'isolated VM')
try:
    # This minimal VM has no RTC driver. Set the guest clock before building synthetic Data.
    time.clock_settime(time.CLOCK_REALTIME,1760000000)
    call('mke2fs','-q','-t','ext4','-b','4096','-i','1048576','-U',info['data_id'],
         '-J','size=64','-E','nodiscard,lazy_itable_init=1,lazy_journal_init=0',str(data))
    with mounted_at(target,str(data)):
        (target/'original').write_text('preserved')
        (target/'root').mkdir(mode=0o700)
        (target/'home').mkdir(mode=0o755)
        home=target/'home/fixture'
        home.mkdir(mode=0o750)
        home.chmod(0o750)
        os.chown(home,1000,1000)
        (home/'original').write_text('uos data')
    time.clock_settime(time.CLOCK_REALTIME,1760000060)
    populate()
except subprocess.CalledProcessError as exc:
    print(exc.stderr[-1200:])
    with data.open('rb') as stream:
        stream.seek(1024)
        sb=stream.read(1024)
        print('mount/write/check times:',[int.from_bytes(sb[v:v+4],'little') for v in (44,48,64)])
    raise
"""


def snapshot(disk):
    with disk.open('rb') as f:
        header=f.read(gpt.B*6)
        f.seek(8*gpt.B)
        check(f.read(len(sim.TAG))==sim.TAG,'marker')
        f.seek(-5*gpt.B,2)
        return header+f.read()


def account_test(folder,disk,info,after):
    check(disk==folder/'target.raw' and disk.resolve()==disk and disk.stat().st_nlink==1 and
          folder.parent==build.CACHE and snapshot(disk)==after,'disposable target')
    swap=uuid.UUID(info['swap_id'])
    with disk.open('r+b') as dev:
        dev.seek(info['new'][6][0]*512+1036)
        dev.write(swap.bytes)
        dev.seek(info['new'][6][0]*512+4086)
        dev.write(b'SWAPSPACE2')
    cfg=dict(disk='vda',parts=info['new'],bytes=0,sha256='',anchor=1,
             volume=info['volume'],swap=str(swap),data=info['data_id'])
    base,_=boot.bootstrap(boot.build.IMAGE)
    layer=build.Cpio()
    layer.add('network.tar',bytes(10240),stat.S_IFREG|0o600)
    layer.add('TRAILER!!!',mode=0)
    entry,files=boot.independent(dict(cfg,internet=info['internet']))
    src=files[boot.ENTRY][1]
    src=replace(src,b'    radio()\n',b"    check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'lab')\n")
    src=replace(src,b"sys.argv[1]=='tty1'",b"sys.argv[1]=='ttyAMA0'")
    src=replace(src,b'def create_password():',b'def create_password():\n    return os.urandom(24).hex().encode()')
    src=replace(src,b'    enter()\n',b"""    check(cmd('findmnt','-nro','SOURCE','-M',str(root))=='/dev/vda8','root')
    check(not any('/dev/vda5' in row for row in Path('/proc/mounts').read_text().splitlines()),'Data')
    check(all(Path('/sys/class/block/vda'+str(i)+'/ro').read_text().strip()=='1' for i in range(1,8)),'guard')
    check(not (root/'etc/kirin/first-login').exists(),'password pending')
    check(cmd('chroot',str(root),'/usr/bin/passwd','-S','ubuntu').split()[1]=='P','locked')
    check(not (root/'run/profile.py').exists(),'installer leaked')
    shadow=hashlib.sha256((root/'etc/shadow').read_bytes()).digest()
    record=root/'home/ubuntu/.account-test'
    if 'second_pass' in args:
        check(record.read_bytes()==shadow,'changed password or home')
        for name in ('sys','dev','proc'):
            cmd('mount','--bind','/'+name,str(root/name))
        try:
            cmd('mount','-t','tmpfs','-o','mode=0755','tmpfs',str(root/'run'))
            try:
                probe=root/'run/factory_sharing.py'
                probe.write_bytes(Path('/factory_sharing.py').read_bytes())
                result=sp.run(['chroot',str(root),'/usr/bin/python3','-ISBu','/run/factory_sharing.py'],
                              capture_output=True,timeout=90)
                print(result.stdout.decode(),result.stderr.decode(),flush=True)
                sharing_ok=result.returncode==0 and b'FACTORY-SHARING-OK' in result.stdout
            finally:
                cmd('umount',str(root/'run'))
        finally:
            for name in ('proc','dev','sys'):
                cmd('umount',str(root/name))
        if not sharing_ok:
            cmd('umount',str(root))
            os.sync()
            libc.reboot(0x4321fedc)
    else:
        record.write_bytes(shadow)
    cmd('umount',str(root))
    os.sync()
    print('FACTORY-ACCOUNT-OK',flush=True)
    libc.reboot(0x4321fedc)
""")
    files[boot.ENTRY]=0o600,src
    files['factory_sharing.py']=0o600,(build.LAB/'factory_sharing.py').read_bytes()
    import gzip
    (folder/'account.cpio').write_bytes(base+gzip.compress(layer.raw)+boot.split.maintenance.pack(entry,files))
    for suffix in ('',' second_pass'):
        args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
              '-m','3072','-display','none','-no-user-config','-nodefaults','-nic','none',
              '-monitor','none','-serial','stdio','-no-reboot','-kernel',build.CACHE/'generic.kernel',
              '-initrd','account.cpio','-append','console=ttyAMA0 loglevel=4 factory_share_lab '+boot.split.FLAGS+suffix,
              '-drive','file=target.raw,format=raw,if=none,id=lab',
              '-device','virtio-blk-device,drive=lab,logical_block_size=4096,physical_block_size=4096,discard=off,write-zeroes=off']
        result=subprocess.run(args,cwd=folder,input=b'\n',capture_output=True,timeout=180)
        check(result.returncode==0 and b'FACTORY-ACCOUNT-OK' in result.stdout and
              b'Kernel panic' not in result.stdout and snapshot(disk)==after,result.stdout[-1200:])
        print('Verified account setup'+suffix,flush=True)
        if suffix:
            check(b'FACTORY-SHARING-OK' in result.stdout,'sharing result')
            print('Verified optional sharing, readback and Data protection',flush=True)


def run(media, files, release, *, small=False, internet=True, rejoin=False):
    media=factory_jammy.verify_media(media)
    size=(244140<<20) if small else kit.SIZE
    parts=reference()
    delta=(size-kit.SIZE)//512
    parts[4][1]+=delta
    for row in parts[5:]:
        row[0]+=delta
    init=INIT
    mock=MOCK
    if rejoin:
        from trial import return_seven as merge
        check(not small,'one fixture only')
        split=[]
        for start,length in zip((1,301,1837,27437,39725,466599,478887,417447),
                                (300,1536,25600,12288,377722,12288,8192,49152)):
            split.append([start*2048,length*2048])
        buf=bytearray(sim.headers(split))
        pos=2*gpt.B+7*128+56
        buf[pos:pos+72]='KirinUbuntu'.encode('utf-16le').ljust(72,b'\0')
        seed=merge.repair_checksums(buf)
        before=merge.joined(seed)
        parts=gpt.geometry(before,size//gpt.B)
        init=replace(init,b'test ! -e /dev/vda8',b'test -b /dev/vda8')
        src=pkg.read('return_seven.py')
        mock=src[src.index(b'def repair_checksums'):]+MOCK
        mock=replace(mock,b"==info['table'],'isolated VM'",b"=="+repr(pkg.digest(seed)).encode()+b",'isolated VM'")
        mock=replace(mock,b'    populate()',b"""    old_id=info['volume']
    info['volume']=str(uuid.uuid4())
    call('mke2fs','-q','-t','ext4','-b','4096','-U',info['volume'],'-E','nodiscard','/dev/vda8')
    with mounted_at(target,'/dev/vda8'):
        (target/'etc/kirin').mkdir(parents=True)
        (target/'etc/kirin/partition-v1').write_bytes(b'jammy-independent-1\\n')
    info['table']=hashlib.sha256(table()).hexdigest()
    consolidate(False)
    consolidate(True)
    info['table']=hashlib.sha256(table()).hexdigest()
    info['volume']=old_id
    populate()""")
    else:
        seed=before=sim.headers(parts,size=size)
    payload,info=kit.payload(files,release,before,*[str(uuid.uuid4()) for _ in range(3)],
                             size=size,parts=parts,internet=internet)
    info['swap_id']=str(uuid.uuid4())
    payload['start.py']=0o600,kit.worker()+b'\ninfo='+repr(info).encode()+b'\n'+mock
    layer=build.Cpio()
    layer.add('factory22',init.replace(b'510740398080',str(size).encode()))
    layer.add('kit.tar',pkg.tar(payload),stat.S_IFREG|0o600)
    layer.add('TRAILER!!!',mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='functional-') as folder:
        folder=Path(folder)
        sim.seed(folder)
        disk=folder/'target.raw'
        with disk.open('r+b') as f:
            if small:
                f.truncate(size)
            f.write(seed[:6*gpt.B])
            f.seek(-5*gpt.B,2)
            f.write(seed[6*gpt.B:])
        (folder/'ram.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+layer.raw)
        for phase in ('create','verify'):
            first=phase=='create'
            check(disk.resolve()==disk and disk.stat().st_nlink==1 and disk.stat().st_size==size
                  and snapshot(disk)==(seed if first else after),'synthetic fixture')
            cmd=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max',
                 '-smp','4','-m','3072','-display','none','-nodefaults','-no-user-config','-nic','none',
                 '-monitor','none','-serial','stdio','-no-reboot','-kernel',build.CACHE/'generic.kernel',
                 '-initrd','ram.cpio','-append','console=ttyAMA0 panic=1 loglevel=4 noresume factory_lab_'+phase+' rdinit=/factory22']
            if first:
                cmd+=['-drive','file='+str(media)+',format=raw,if=none,id=src,readonly=on',
                      '-device','virtio-blk-device,drive=src']
            cmd+=['-drive','file=target.raw,format=raw,if=none,id=root'+('' if first else ',readonly=on'),
                  '-device','virtio-blk-device,drive=root,logical_block_size=4096,physical_block_size=4096,discard=off,write-zeroes=off']
            p=subprocess.run(cmd,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,timeout=1200)
            print(p.stdout.split(b'Kernel panic')[0][-2400:].decode(errors='replace'),flush=True)
            check(p.returncode==0 and b'FACTORY-VERIFIED' in p.stdout and b'Kernel panic' not in p.stdout,phase)
            after=snapshot(disk)
            check(gpt.geometry(after,size//gpt.B)==info['new'],'GPT readback')
        account_test(folder,disk,info,after)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image',type=Path)
    parser.add_argument('release',type=Path)
    parser.add_argument('--small',action='store_true')
    parser.add_argument('--rejoin',action='store_true')
    parser.add_argument('--lan-only',action='store_true')
    args=parser.parse_args()
    folder=args.release.absolute()
    check(folder.resolve()==folder and folder.parent==pkg.ROOT/'references/jammy/kirin-packages','release directory')
    plan=json.loads((folder/'plan.json').read_bytes())
    check(plan['packages']==json.loads((pkg.ROOT/'evidence/kirin-packages.json').read_bytes())['package_sha256'],'release')
    run(args.image,{n+'.deb':(0o600,(folder/(n+'.deb')).read_bytes()) for n in pkg.VERSIONS},plan,small=args.small,internet=not args.lan_only,rejoin=args.rejoin)
