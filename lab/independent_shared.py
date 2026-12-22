"""Exercise Independent Shared only on an isolated, disposable ARM64 GPT fixture."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import uuid

from lab import build, jammy_shape, partition_split as split, vm
from lab.build import check
from scripts.jammy_media import digest
from trial import system_build

SETUP = b"""
test "$(blockdev --getsize64 /dev/vda5)" = 301989888
mke2fs -q -t ext4 -U DATA_UUID -b 4096 -m 1 -E lazy_itable_init=0,lazy_journal_init=0 /dev/vda5
mount -t ext4 /dev/vda5 /host
mkdir -m 700 /host/root
mkdir /host/home
mkdir /host/home/test-user
/bin/busybox chmod 755 /host/home
/bin/busybox chmod 750 /host/home/test-user
stat -c %i /host/home >/run/parent
stat -c %i /host/home/test-user >/run/user
/bin/busybox chown 1000:1000 /host/home/test-user
echo preserved >/host/root/proof
echo private >/host/other
stat -c %i /host/root >/run/anchor
umount /host
for slot in 1 2 3 4 5 6 7; do blockdev --setro /dev/vda$slot; done
mount -t squashfs -o ro /dev/vdb /newroot
mount -t tmpfs -o mode=0755 tmpfs /newroot/mnt
for dir in sys dev proc run; do mount --bind /$dir /newroot/$dir; done
cp /shared.py /run/shared.py
/bin/busybox chroot /newroot /usr/bin/python3 -ISBu /run/shared.py
test "$(blockdev --getro /dev/vda5)" = 1
e2fsck -fn /dev/vda5
mount -t ext4 -o ro,noload /dev/vda5 /host
grep -qx preserved /host/root/proof
grep -qx private /host/other
grep -qx saved /host/Shared/Documents/test
grep -qx roundtrip /host/home/test-user/doc
test "$(stat -c %a /host/Shared)" = 700
test "$(stat -c %u /host/Shared/Documents/test)" = 1000
test "$(readlink /host/home/test-user/Shared)" = /data/Shared
test "$(stat -c %u /host/home/test-user/Shared)" = 1000
umount /host
echo SHARED-OK
poweroff -f
"""

EXERCISE = b"""
check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(), 'simulation only')
cfg['anchor'] = int(Path('/run/anchor').read_text())
PUBLIC.mkdir(mode=0o700)
with prepare():
    dev = device(cfg)
    check(dev == Path('/dev/vda5'), 'wrong device')
    def reject(fn):
        try:
            fn()
        except RuntimeError:
            return
        raise AssertionError('unsafe state was accepted')
    reject(lambda: device(dict(cfg, table='0'*64)))
    reject(lambda: attach(dev, dict(cfg, anchor=0), create=True))
    reject(lambda: attach(dev, dict(cfg, data=cfg['swap']), create=True))
    attach(dev,cfg,create=True,preview=True,provision=uos_shortcut)
    check(flag(dev) == 1 and not data_rows(dev), 'preview changed state')
    attach(dev,cfg,create=True,provision=uos_shortcut)
    published(dev,cfg)
    child = os.fork()
    if not child:
        os.setgroups([])
        os.setgid(1000)
        os.setuid(1000)
        check(not os.access(PRIVATE, os.X_OK) and not (PUBLIC/'other').exists(), 'outer visible')
        (PUBLIC/'Documents/test').write_text('saved\\n')
        os._exit(0)
    check(os.waitpid(child, 0)[1] == 0, 'user write failed')
    os.chdir(PUBLIC)
    try:
        detach(dev,cfg)
    except subprocess.CalledProcessError:
        published(dev,cfg)
    else:
        raise AssertionError('busy folder detached')
    os.chdir('/')
    detach(dev,cfg)
    check(not os.access(OUTER/'other', os.F_OK), 'factory tree is still mounted')
    reject(lambda: attach(dev,cfg,create=True))
    reject(lambda: attach(dev,dict(cfg,inode=0)))
    check(flag(dev) == 1 and not data_rows(dev), 'refusal changed state')
    attach(dev,cfg)
    check((PUBLIC/'Documents/test').read_text()=='saved\\n','persistence')
    import types
    s=types.SimpleNamespace(**globals())
    record=dict(home=int(Path('/run/user').read_text()), parent=int(Path('/run/parent').read_text()))
    view=types.SimpleNamespace(**home_api)
    view.TARGET.mkdir(mode=0o700)
    view.expose(s,dev,cfg,record,preview=True)
    reject(lambda: view.expose(s,dev,cfg,dict(record,home=record['parent'])))
    reject(lambda: view.expose(s,dev,cfg,dict(record,parent=0)))
    published(dev,cfg)
    view.expose(s,dev,cfg,record)
    view.check_views(s,dev,cfg,record)
    reject(lambda: detach(dev,cfg))
    child=os.fork()
    if not child:
        os.setgroups([])
        os.setgid(1000)
        os.setuid(1000)
        check(not os.access(PRIVATE,os.X_OK) and not (view.TARGET/'other').exists(), 'Data leak')
        p=view.TARGET/'doc'
        p.write_bytes((PUBLIC/'Documents/test').read_bytes())
        check(p.read_bytes()==b'saved\\n','first direction')
        p.write_bytes(b'roundtrip\\n')
        (PUBLIC/'Projects/copy').write_bytes(p.read_bytes())
        os._exit(0)
    check(os.waitpid(child,0)[1]==0,'user copy failed')
    os.chdir(view.TARGET)
    try:
        view.hide(s,dev,cfg,record)
    except subprocess.CalledProcessError:
        view.check_views(s,dev,cfg,record)
    else:
        raise AssertionError('busy home detached')
    os.chdir('/')
    view.hide(s,dev,cfg,record)
    published(dev,cfg)
    check(not view.TARGET.is_mount() and (PUBLIC/'Projects/copy').read_bytes()==b'roundtrip\\n','off')
    view.expose(s,dev,cfg,record)
    check((view.TARGET/'doc').read_bytes()==b'roundtrip\\n','on')
    view.hide(s,dev,cfg,record)
    detach(dev,cfg)
    check(flag(dev) == 1 and not data_rows(dev), 'still online')
"""

def run():
    split.assets()
    media = jammy_shape.MEDIA
    check(media.resolve() == media and media.is_relative_to(build.CACHE.parent)
          and (media.stat().st_size, digest(media)) == jammy_shape.PIN, 'Jammy tools')
    parts = split.plan(split.synthetic(split.ORIGINAL), split.BLOCKS, split.ORIGINAL, split.SMALL)
    table = split.synthetic(parts)
    cfg = dict(disk='vda', parts=parts, sectors=vm.SIZE//512, table=hashlib.sha256(table).hexdigest(),
               data=str(uuid.uuid4()), swap=str(uuid.uuid4()))
    src = (build.LAB.parent/'trial/independent/shared.py').read_bytes().replace(b'\r\n', b'\n')
    src = system_build.replace(src.split(b"if __name__ ==")[0], b"name == 'sdd'", b"name == 'vda'")
    # This VM kernel has no hibernation interface. Supply the idle value in the fixture only.
    src = system_build.replace(src, b"Path('/sys/power/resume').read_text()",
                               b"(Path('/sys/power/resume').read_text() if Path('/sys/power/resume').exists() else '0:0')")
    src += (build.LAB.parent/'trial/independent/shared_setup.py').read_bytes().replace(b'\r\n', b'\n')
    home = (build.LAB.parent/'trial/independent/uos_home.py').read_text(encoding='utf8')
    src += b"\nhome_api={'__name__':'view'}\nexec(" + repr(home).encode() + b",home_api)\n"
    src += b'\ncfg=' + repr(cfg).encode() + EXERCISE
    compile(src, 'lab-share', 'exec')
    init = split.INIT.replace(b'test ! -e /dev/vdb', b'test "$(blockdev --getro /dev/vdb)" = 1')
    c = build.Cpio()
    c.add('checkshare', init + SETUP.replace(b'DATA_UUID', cfg['data'].encode()))
    c.add('shared.py', src)
    c.add('TRAILER!!!', mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='shared-') as temp:
        folder = Path(temp)
        check(folder.resolve().parent == build.CACHE.resolve(), 'workspace')
        disk = folder/'test.raw'
        vm.create_disk(disk)
        vm.fixture(disk, folder)
        with disk.open('r+b') as f:
            f.write(table[:6*4096])
            f.seek(-5*4096, 2)
            f.write(table[6*4096:])
            f.seek(vm.SWAP_START+1036)
            f.write(uuid.UUID(cfg['swap']).bytes)
            f.seek(vm.SWAP_START+4086)
            f.write(b'SWAPSPACE2')

        def protected():
            vm.fixture(disk, folder)
            with disk.open('rb') as f:
                h = hashlib.sha256(f.read(parts[4][0]*512))
                f.seek(sum(parts[4])*512)
                for block in iter(lambda: f.read(4 << 20), b''):
                    h.update(block)
            return h.digest()

        before = protected()
        (folder/'test.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
        cmd = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
               '-smp', '2', '-m', '1024', '-display', 'none', '-no-user-config', '-nodefaults',
               '-nic', 'none', '-monitor', 'none', '-serial', 'stdio', '-no-reboot',
               '-kernel', build.CACHE/'generic.kernel', '-initrd', 'test.cpio', '-append',
               'console=ttyAMA0 panic=1 loglevel=4 noresume kirin_partition kirin_split_lab rdinit=/checkshare',
               '-drive', f'file={media},format=raw,if=none,id=tools,readonly=on',
               '-device', 'virtio-blk-device,drive=tools',
               '-drive', 'file=test.raw,format=raw,if=none,id=lab',
               '-device', 'virtio-blk-device,drive=lab,logical_block_size=4096,physical_block_size=4096']
        result = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120)
        check(not result.returncode and b'SHARED-OK' in result.stdout and b'Kernel panic' not in result.stdout,
              result.stdout.split(b'Kernel panic')[0][-1350:])
        check(protected() == before, 'partition other than Data changed')
        print('ARM64 Shared and UOS Home: isolation, copy, busy refusal, off/on and offline check passed.')


if __name__ == '__main__':
    run()
