"""Target-size dry lab. Only newly created, tagged sparse files and synthetic content."""
import hashlib
import json
import lzma
import uuid
from pathlib import Path
import stat
import struct
import subprocess
import tarfile
import tempfile
from zlib import crc32

from lab import build, vm
from lab.build import check
from scripts.partition_plan import B, MIB, ENTRY, HEADER, geometry

SIZES = (300, 1536, 12288, 12288, 391034, 12288, 8192, 49152)
ORDER = (1, 2, 3, 4, 5, 8, 6, 7)
SIZE = 487080*MIB
TAG = b'KIRIN-FUNCTIONAL-LAB'
PAYLOAD = 6924376988


def parts():
    start = 1
    result = [None]*8
    for i in ORDER:
        result[i-1] = [start*2048, SIZES[i-1]*2048]
        start += SIZES[i-1]
    check((start+1)*MIB == SIZE, 'target geometry')
    return result


def headers(layout=None, *, size=SIZE):
    layout = parts() if layout is None else layout
    blocks = size//B
    buf = bytearray(11*B)
    struct.pack_into('<B3sB3sII', buf, 446, 0, bytes(3), 238, b'\xff'*3, 1, blocks-1)
    buf[510:512] = b'\x55\xaa'
    for i, (start, length) in enumerate(layout):
        name = vm.PARTS[i][0] if i < 7 else 'Ubuntu'
        kind = uuid.UUID(vm.TYPES.get(name, vm.TYPES['data'])).bytes_le
        ENTRY.pack_into(buf, 2*B+i*128, kind, vm.guid('lab-'+name), start//8, (start+length)//8-1,
                        int(i == 5), name.encode('utf-16-le'))
    buf[6*B:10*B] = buf[2*B:6*B]
    for off, here, other, idx in ((B, 1, blocks-1, 2), (10*B, blocks-1, 1, blocks-5)):
        HEADER.pack_into(buf, off, b'EFI PART', 65536, HEADER.size, 0, 0, here, other,
                         6, blocks-6, vm.guid('functional-disk'), idx, 128, 128, crc32(buf[2*B:6*B]))
        struct.pack_into('<I', buf, off+16, crc32(buf[off:off+HEADER.size]))
    check(geometry(buf, blocks) == layout, 'synthetic GPT')
    return bytes(buf)


def packages():
    expected = json.loads((build.LAB.parent / 'evidence/inputs.json').read_bytes())
    files = {}
    for suite in ('noble',):
        raw = (build.inputs.REF / (suite+'.xz')).read_bytes()
        check(hashlib.sha256(raw).hexdigest() == expected[suite]['index_sha256'], 'index')
        files.update({r['Package']: r for r in build.inputs.packages(lzma.decompress(raw).decode())
                      if r['Package'] in ('rsync','libpopt0')})
    for name in ('rsync','libpopt0'):
        r = files[name]
        path = build.DEBS/(name+'.deb')
        check(not path.is_symlink() and r['Architecture']=='arm64' and r['Filename'].startswith('pool/'), 'package')
        build.download(path, 'https://ports.ubuntu.com/ubuntu-ports/'+r['Filename'], r['SHA256'])
        print(name, r['Version'], path.stat().st_size, flush=True)


def fixture(folder):
    p = folder/'target.raw'
    check(folder.resolve().parent == build.CACHE.resolve() and folder.name.startswith('functional-')
          and not folder.is_symlink() and not p.is_symlink() and p.is_file()
          and p.stat().st_nlink == 1 and p.stat().st_size == SIZE, 'lab folder')
    with p.open('rb') as f:
        head = f.read(6*B)
        f.seek(8*B)
        check(f.read(len(TAG)) == TAG, 'missing marker')
        f.seek(-5*B, 2)
        check(head+f.read(5*B) == headers(), 'synthetic disk only')


def seed(folder):
    import msvcrt
    import win32file
    check(folder.resolve().parent == build.CACHE.resolve() and folder.name.startswith('functional-')
          and not folder.is_symlink(), 'temporary lab folder')
    h = headers()
    path = folder/'target.raw'
    with path.open('xb') as f:
        win32file.DeviceIoControl(msvcrt.get_osfhandle(f.fileno()), 0x900c4, None, 0)
        check(path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_SPARSE_FILE, 'require sparse NTFS file')
        f.write(h[:6*B])
        f.seek(8*B)
        f.write(TAG)
        f.seek(SIZE-5*B)
        f.write(h[6*B:])
    fixture(folder)


PRE = b"""#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
grep -qw kirin_functional_lab /proc/cmdline
grep -q 'linux,dummy-virt' /proc/device-tree/compatible
test "$(blockdev --getsize64 /dev/vda)" = 510740398080
test "$(blockdev --getss /dev/vda)" = 4096
test "$(dd if=/dev/vda bs=4096 skip=8 count=1 2>/dev/null | head -c20)" = KIRIN-FUNCTIONAL-LAB
test ! -e /dev/vdb
"""

HIBERNATE = b"""
grep -qw disk /sys/power/state
grep -qw shutdown /sys/power/disk
if grep -qw kirin_lab_restore /proc/cmdline; then
    echo LAB-RESUME-BEGIN
    echo "$(cat /sys/class/block/vda7/dev)" > /sys/power/resume
    echo LAB-RESUME-FAILED
    poweroff -f
    exit 1
fi
mkswap -L SWAP /dev/vda7 >/dev/null
swapon /dev/vda7
test "$(awk '$1=="/dev/vda7" {print $3}' /proc/swaps)" = 8388604
echo "$(cat /sys/class/block/vda7/dev)" > /sys/power/resume
test "$(cat /sys/power/resume)" = "$(cat /sys/class/block/vda7/dev)"
echo shutdown >/sys/power/disk
dd if=/dev/urandom bs=1M count=48 of=/run/pattern 2>/dev/null
sha256sum /run/pattern >/run/digest
echo LAB-HIBERNATE-BEGIN
sync
echo disk >/sys/power/state
sha256sum -c /run/digest
swapoff /dev/vda7
echo LAB-HIBERNATE-PASS
"""

PAIR = b"""
/bin/busybox date -u -s @1767225600 >/dev/null
rsync --version | head -n1
for i in 3 4 6; do
    mke2fs -q -t ext4 -b 4096 -m 5 -E lazy_itable_init=1,lazy_journal_init=1 /dev/vda$i
done
mount /dev/vda6 /host
fallocate -l 9019023415 /host/recovery-space
stat -f -c 'LAB-RECOVERY %S %b %f %a' /host
umount /host
e2fsck -fn /dev/vda6
mount /dev/vda3 /host
mount /dev/vda4 /newroot
mkdir /host/etc /host/usr
echo before >/host/etc/version
dd if=/dev/urandom of=/host/usr/proof bs=1M count=4 2>/dev/null
(cd /host && sha256sum etc/version usr/proof >/run/verify)
fallocate -l FILL_BYTES /host/usr/payload
echo previous >/newroot/stale
echo LAB-COPY-BEGIN
rsync -axX --delete-after /host/ /newroot/
sync
test ! -e /newroot/stale
(cd /newroot && sha256sum -c /run/verify)
test "$(stat -c %s /newroot/usr/payload)" = FILL_BYTES
test "$(stat -c %b /newroot/usr/payload)" -gt 13000000
stat -f -c 'LAB-PAIR %S %b %f %a' /newroot
echo changed >/host/etc/version
fallocate -l 3221225472 /host/update-temp
sync
stat -f -c 'LAB-STAGED %S %b %f %a' /host
umount /host
umount /newroot
e2fsck -fn /dev/vda3
e2fsck -fn /dev/vda4
mount -o ro,noload /dev/vda4 /host
(cd /host && sha256sum -c /run/verify)
test ! -e /host/update-temp
umount /host
mount -o ro,noload /dev/vda3 /host
grep -qx changed /host/etc/version
umount /host
echo LAB-PAIR-PASS
"""


def phase(name):
    check(name in ('pair','hibernate'), 'fixed scenario')
    guard = ''.join(f'test "$(cat /sys/class/block/vda{i}/{key})" = {val}\n'
                    for i, pair in enumerate(parts(), 1) for key, val in zip(('start','size'), pair))
    steps = HIBERNATE if name == 'hibernate' else PAIR.replace(b'FILL_BYTES', str(PAYLOAD-4*MIB-7).encode())
    return PRE+guard.encode()+steps+b'\nsync\necho LAB-FINISHED\npoweroff -f\n'


def payload(name):
    c = build.Cpio()
    with tarfile.open(build.inputs.REF/build.inputs.BASE) as base:
        if name == 'hibernate':
            for tool in ('mkswap','swapon','swapoff'):
                c.add('sbin/'+tool, build.get(base,'usr/sbin/'+tool))
        else:
            for src, dst in [('libcrypto.so.3','libcrypto.so.3'), ('liblz4.so.1.9.4','liblz4.so.1'),
                             ('libxxhash.so.0.8.2','libxxhash.so.0')]:
                c.add('lib/aarch64-linux-gnu/'+dst, build.get(base,src))
            with build.deb('rsync') as pkg:
                c.add('bin/rsync', build.get(pkg,'usr/bin/rsync'))
            with build.deb('libpopt0') as pkg:
                c.add('lib/aarch64-linux-gnu/libpopt.so.0', build.get(pkg,'libpopt.so.0.0.2'))
    c.add('functional',phase(name))
    c.add('TRAILER!!!',mode=0)
    return c.raw


def run(name):
    check(name in ('pair','hibernate'), 'scenario')
    if name == 'pair':
        packages()
    kernel = 'aws' if name == 'hibernate' else 'generic'
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='functional-') as temp:
        folder = Path(temp)
        seed(folder)
        (folder/'init.cpio').write_bytes((build.CACHE/(kernel+'.cpio')).read_bytes()+payload(name))
        fixture(folder)
        args = [build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max',
                '-smp','1','-m','1024','-display','none','-no-user-config','-nodefaults',
                '-nic','none','-monitor','none','-serial','stdio','-no-reboot',
                '-kernel',build.CACHE/(kernel+'.kernel'),'-initrd','init.cpio','-append',
                'console=ttyAMA0 panic=1 loglevel=6 nokaslr kirin_functional_lab rdinit=/functional',
                '-drive','file=target.raw,format=raw,if=none,id=lab,discard=unmap,detect-zeroes=unmap',
                '-device','virtio-blk-device,drive=lab,logical_block_size=4096,physical_block_size=4096']

        def boot():
            fixture(folder)
            result = subprocess.run(args,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT,timeout=600)
            out = result.stdout
            for line in out.splitlines():
                if b'LAB-' in line or b'PM: hibernation:' in line or b'Image restored' in line:
                    print(line.decode(errors='replace'),flush=True)
            check(not result.returncode and b'Kernel panic' not in out,
                  (name, out.split(b'Kernel panic')[0][-900:]))
            fixture(folder)
            return out

        def signature():
            with (folder/'target.raw').open('rb') as f:
                f.seek(parts()[6][0]*512+B-10)
                return f.read(10)

        out = boot()
        if name == 'hibernate':
            check(b'LAB-HIBERNATE-BEGIN' in out and b'LAB-FINISHED' not in out
                  and signature() == b'S1SUSPEND\0', ('image not saved',out[-600:]))
            print('LAB-SUSPEND-SIGNATURE',flush=True)
            args[args.index('-append')+1] += ' kirin_lab_restore'
            out = boot()
            check(b'LAB-RESUME-BEGIN' in out and b'LAB-HIBERNATE-PASS' in out
                  and b'LAB-RESUME-FAILED' not in out and signature() == b'SWAPSPACE2',
                  ('not resumed',out[-700:]))
        check(b'LAB-FINISHED' in out, (name, out[-900:]))


if __name__ == '__main__':
    run('pair')
    run('hibernate')
