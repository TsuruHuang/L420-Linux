"""Two offline ARM64 boots. Only disposable synthetic files, no device arguments."""
import hashlib
import io
from pathlib import Path
import sqlite3
import struct
import subprocess
import tarfile
import tempfile
import uuid

import zstandard
from lab import build, partition_split as split, vm
from lab.build import check
from scripts import independent_backup as backup

SEED = b"""
test "$(blockdev --getsize64 /dev/vdb)" = 100663296
test ! -e /dev/vdc
mke2fs -q -b 4096 -t ext4 -m 1 -E lazy_itable_init=0,lazy_journal_init=0 /dev/vda8
mount -t ext4 /dev/vda8 /newroot
mkdir -m 700 /newroot/user
cp /test.db /newroot/user/check.db
chmod 600 /newroot/user/check.db
/bin/busybox ln -s user/check.db /newroot/link
echo jammy-independent-1 >/newroot/marker
umount /newroot
debugfs -w -R 'ea_set /marker user.check valid' /dev/vda8
blockdev --setro /dev/vda8
e2fsck -fn /dev/vda8
e2image -ra /dev/vda8 - > /dev/vdb
sync
blockdev --setrw /dev/vda8
mount -t ext4 /dev/vda8 /newroot
rm /newroot/user/check.db
echo changed >/newroot/marker
umount /newroot
"""
VERIFY = b"""
test "$(blockdev --getro /dev/vda)" = 1
e2fsck -fn /dev/vda8
debugfs -R 'ea_get /marker user.check' /dev/vda8 | grep -q valid
mount -t ext4 -o ro,noload /dev/vda8 /newroot
grep -qx jammy-independent-1 /newroot/marker
test "$(readlink /newroot/link)" = user/check.db
test "$(stat -c %a /newroot/user)" = 700
test "$(stat -c %a /newroot/user/check.db)" = 600
cmp /newroot/link /test.db
umount /newroot
"""


def run():
    split.assets()
    parts = split.plan(split.synthetic(split.ORIGINAL), split.BLOCKS, split.ORIGINAL, split.SMALL)
    table = split.synthetic(parts)
    offset, size = (n * 512 for n in parts[7])
    check(split.geometry(table, split.BLOCKS) == parts and size == 96 << 20, 'synthetic layout')
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='restore8-') as temp:
        folder = Path(temp)
        check(folder.resolve().parent == build.CACHE.resolve(), 'test folder')
        disk, image = folder/'target.raw', folder/'copy.raw'
        vm.create_disk(disk)
        vm.fixture(disk, folder)
        with disk.open('r+b') as f:
            f.write(table[:6*4096])
            f.seek(-5*4096, 2)
            f.write(table[6*4096:])
        with image.open('xb') as f:
            f.truncate(size)
        db = sqlite3.connect(folder/'test.db')
        db.executescript('CREATE TABLE test(n); INSERT INTO test VALUES (42);')
        check(db.execute('PRAGMA integrity_check').fetchone() == ('ok',), 'sample database')
        db.close()

        def protected():
            vm.fixture(disk, folder)
            h = hashlib.sha256()
            with disk.open('rb') as f:
                for start, length in ((0, offset), (offset+size, vm.SIZE-offset-size)):
                    f.seek(start)
                    while length:
                        data = f.read(min(length, 4 << 20))
                        check(data, 'fixture truncated')
                        h.update(data)
                        length -= len(data)
            return h.digest()

        original = protected()

        def boot(seed):
            check(protected() == original, 'protected bytes before boot')
            c = build.Cpio()
            with tarfile.open(build.inputs.REF/build.inputs.BASE) as tar:
                c.add('sbin/e2image', build.get(tar, 'usr/sbin/e2image'))
            c.add('test.db', (folder/'test.db').read_bytes())
            init = split.INIT.replace(b'exec </dev/console >/dev/console 2>&1', b'exec </dev/console >/dev/console 2>&1\nset -x')
            if seed:
                init = init.replace(b'test ! -e /dev/vdb', b'test -b /dev/vdb')
            c.add('probe8', init + (SEED if seed else VERIFY) + b'\nsync\necho LAB8-OK\npoweroff -f\n')
            c.add('TRAILER!!!', mode=0)
            (folder/'lab.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
            args = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
                    '-smp', '2', '-m', '1024', '-display', 'none', '-no-user-config', '-nodefaults',
                    '-nic', 'none', '-monitor', 'none', '-serial', 'stdio', '-no-reboot',
                    '-kernel', build.CACHE/'generic.kernel', '-initrd', 'lab.cpio', '-append',
                    'console=ttyAMA0 panic=1 loglevel=4 noresume kirin_split_lab rdinit=/probe8']
            # This virt board enumerates its virtio-mmio slots in reverse order.
            # The guest independently checks both capacities and the GPT fixture tag.
            for i, file in enumerate((image, disk) if seed else (disk,)):
                check(file.resolve().parent == folder and file.is_file() and not file.is_symlink()
                      and file.stat().st_nlink == 1, 'fixture path')
                args += ['-drive', f'file={file.name},format=raw,if=none,id=d{i}' + ('' if seed else ',readonly=on'),
                         '-device', f'virtio-blk-device,drive=d{i},logical_block_size=4096,physical_block_size=4096']
            result = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=65)
            check(not result.returncode and b'LAB8-OK' in result.stdout and b'Kernel panic' not in result.stdout,
                  result.stdout.split(b'Kernel panic')[0][-1000:] + result.stdout.partition(b'Kernel panic')[2][:150])
            check(protected() == original, 'protected bytes after boot')

        boot(True)
        raw = image.read_bytes()
        check(len(raw) == size, 'copy size')
        volume = str(uuid.UUID(bytes=raw[1128:1144]))
        compressed = zstandard.ZstdCompressor(write_checksum=True).compress(raw)
        wire = struct.pack('>I', len(compressed))+compressed+bytes(4)+hashlib.sha256(compressed).digest()
        spec = backup.archive.receive(io.BytesIO(wire), folder, 8, size)
        decoded = backup.Decoded()
        backup.archive.unpack(folder, spec, decoded)
        check(decoded.finish(8, volume) == backup.sha(raw) and protected() == original, 'recovery source')
        with disk.open('r+b') as f:
            f.seek(offset)
            check(backup.sha(f.read(size)) != backup.sha(raw), 'unchanged target')
            f.seek(offset)
            backup.archive.unpack(folder, spec, f)
            f.seek(offset)
            check(f.read(size) == raw, 'readback')
        boot(False)
        print('ARM64 4Kn restore passed. Files, database bytes, modes, link, xattr and outside bytes verified.')


if __name__ == '__main__':
    run()
