"""Compare space choices on synthetic ARM64 volumes. Never accepts disk paths or deployment inputs."""
import hashlib
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import uuid
from zlib import crc32

from lab import build, partition_split as split, vm
from lab.build import check
from scripts.partition_plan import B, HEADER, ENTRY, MIB, geometry

# One 408 MiB VM disk at a time. The numbers here are MiB, not field recommendations.
ORDER = (1, 2, 3, 4, 5, 8, 6, 7)
START = (2, 2, 25, 25, 221, 19, 16, 96)
CASES = {
    'reserve': START,
    'ubuntu64': (2, 2, 25, 25, 253, 19, 16, 64),
    'rootb16': (2, 2, 25, 16, 230, 19, 16, 96),
    'pair16': (2, 2, 16, 16, 239, 19, 16, 96),
    'combined': (2, 2, 16, 16, 276, 14, 16, 64),
    'swap8': (2, 2, 25, 25, 229, 19, 8, 96),
    'swap4': (2, 2, 25, 25, 233, 19, 4, 96),
}
SWAP_ID = uuid.UUID(bytes_le=vm.guid('capacity-test-swap'))


def layout(sizes):
    check(sizes in CASES.values() and sum(sizes) == 406, 'lab sizes only')
    parts = [None]*8
    start = 1
    for slot in ORDER:
        length = sizes[slot-1]
        parts[slot-1] = [start*2048, length*2048]
        start += length
    return parts


def headers(sizes):
    # Only the synthetic GPT ever crosses the VM boundary.
    raw = bytearray(split.synthetic(split.ORIGINAL))
    for slot, (start, length) in enumerate(layout(sizes), 1):
        p = 2*B+(slot-1)*ENTRY.size
        if slot == 8:
            ENTRY.pack_into(raw, p, ENTRY.unpack_from(raw, 2*B+4*ENTRY.size)[0],
                            vm.guid('Ubuntu'), 0, 0, 0, 'Ubuntu'.encode('utf-16-le'))
        struct.pack_into('<QQ', raw, p+32, start//8, (start+length)//8-1)
    raw[6*B:10*B] = raw[2*B:6*B]
    for pos in (B, 10*B):
        struct.pack_into('<I', raw, pos+88, crc32(raw[2*B:6*B]))
        struct.pack_into('<I', raw, pos+16, 0)
        struct.pack_into('<I', raw, pos+16, crc32(raw[pos:pos+HEADER.size]))
    check(geometry(raw, split.BLOCKS) == layout(sizes), 'lab geometry')
    return bytes(raw)


def direction(sizes):
    old, new = layout(START), layout(sizes)
    return tuple(i for i in ORDER if new[i-1][0] != old[i-1][0])


def relocate(disk, folder, sizes):
    vm.fixture(disk, folder)
    old, new = layout(START), layout(sizes)
    moves = direction(sizes)
    left = [i for i in moves if new[i-1][0] < old[i-1][0]]
    right = [i for i in reversed(moves) if new[i-1][0] > old[i-1][0]]
    with disk.open('r+b') as f:
        check(f.read(6*B) == headers(START)[:6*B], 'not the seeded fixture')
        for n in left+right:
            a, width = old[n-1]
            b, target = new[n-1]
            count = min(width, target) // 2048
            if n == 7:
                # Synthetic swap has no user files. Reinitialize inside the VM only.
                f.seek(a*512)
                page = f.read(B)
                check(b > a and b+target == a+width and page[-10:] == b'SWAPSPACE2'
                      and page[1036:1052] == SWAP_ID.bytes, 'unexpected lab swap')
                continue
            f.seek(a*512+1024)
            sb = f.read(1024)
            check(sb[56:60] == b'\x53\xef\x01\x00' and
                  struct.unpack_from('<I', sb, 4)[0] == count*256, 'shrink not finished')
            # The 1 MiB boundaries guarantee that no source is overwritten before it is read.
            for i in (range(count) if b < a else reversed(range(count))):
                f.seek(a*512+i*MIB)
                data = f.read(MIB)
                check(len(data) == MIB, 'short read')
                f.seek(b*512+i*MIB)
                check(f.write(data) == MIB, 'short write')
        target = headers(sizes)
        f.seek(0)
        f.write(target[:6*B])
        f.seek(-5*B, 2)
        f.write(target[6*B:])


def protected(disk, folder, sizes):
    vm.fixture(disk, folder)
    with disk.open('rb') as f:
        h = hashlib.sha256()
        for before, after in zip(layout(START), layout(sizes)):
            if before == after and (sizes != START or before != layout(START)[4]):
                f.seek(before[0]*512)
                for _ in range(before[1]//2048):
                    h.update(f.read(MIB))
        return h.digest()


PRE = split.INIT.split(b'test "$(cat /sys/class/block/vda6/start)"')[0] + b"""
grep -qw kirin_capacity_lab /proc/cmdline
"""
SEED = b"""
for pair in 3:6 4:6 5:48 6:8 8:5; do
    n=${pair%:*}; amount=${pair#*:}
    dev=/dev/vda$n
    mke2fs -q -t ext4 -b 4096 -m 5 -E lazy_itable_init=0,lazy_journal_init=0 "$dev"
    mount -t ext4 "$dev" /host
    (cd /host
     echo "slot-$n" >name
     dd if=/dev/urandom of=sample bs=1M count="$amount" 2>/dev/null
     sha256sum name sample >proof)
    umount /host
    e2fsck -fn "$dev"
done
"""
VERIFY = b"""
for n in 3 4 5 6 8; do
    dev=/dev/vda$n
    e2fsck -fn "$dev"
    mount -t ext4 -o ro,noload "$dev" /host
    (cd /host
     grep -qx "slot-$n" name
     sha256sum -c proof)
    umount /host
done
"""
RESERVE = b"""
measure() {
    mount -t ext4 -o ro,noload /dev/vda5 /host
    /bin/busybox stat -f -c 'SPACE %b %f %a' /host
    umount /host
}
measure
tune2fs -r 1131 /dev/vda5
measure
tune2fs -r 2828 /dev/vda5
measure
"""


def swap_cycle(mib):
    check(mib in (16, 8, 4), 'fixture swap size')
    return f"""
test "$(wc -l < /proc/swaps)" -eq 1
mkswap -L SWAP -U {SWAP_ID} /dev/vda7 >/dev/null
test "$(blkid -p -s UUID -o value /dev/vda7)" = {SWAP_ID}
test "$(blkid -p -s LABEL -o value /dev/vda7)" = SWAP
swapon /dev/vda7
test "$(awk '$1=="/dev/vda7" {{print $3}}' /proc/swaps)" = {mib*1024-4}
swapoff /dev/vda7
test "$(wc -l < /proc/swaps)" -eq 1
""".encode()


def phase(sizes, step):
    check(sizes in CASES.values() and step in ('seed','shrink','check'), 'unknown test')
    current = layout(sizes if step == 'check' else START)
    guard = ''.join(f'test "$(cat /sys/class/block/vda{i}/{key})" = {val}\n'
                    for i, pair in enumerate(current, 1) for key, val in zip(('start','size'), pair))
    # The VM kernel can start each boot near the epoch. Ensure the next
    # e2fsck runs after the preceding mount, without forcing a resize.
    epoch = 1767225600 + ('seed', 'shrink', 'check').index(step)*3600
    init = PRE + guard.encode() + f'/bin/busybox date -u -s @{epoch}\n'.encode()
    if sizes[6] != START[6] and step in ('seed', 'check'):
        init += swap_cycle(current[6][1]//2048)
    if step == 'seed':
        return init + SEED
    if sizes == START:
        return init + RESERVE + VERIFY
    if step == 'shrink':
        for n in (3, 4, 6, 8):
            if sizes[n-1] < START[n-1]:
                init += (f'e2fsck -fp /dev/vda{n}\nresize2fs /dev/vda{n} {sizes[n-1]*256}\n'
                         f'e2fsck -fn /dev/vda{n}\n').encode()
        return init
    return init + b'e2fsck -fp /dev/vda5\nresize2fs /dev/vda5\n' + VERIFY


def run():
    resize = split.assets()
    with tarfile.open(build.inputs.REF/build.inputs.BASE) as base:
        tune = build.get(base, 'usr/sbin/tune2fs')
        swap_tools = {name: build.get(base, 'usr/sbin/'+name) for name in ('mkswap','swapon','swapoff')}
    for label, sizes in CASES.items():
        with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='capacity-') as temp:
            folder = Path(temp)
            check(folder.resolve().parent == build.CACHE.resolve(), 'fixture workspace')
            disk = folder/'capacity.raw'
            vm.create_disk(disk)
            vm.fixture(disk, folder)
            first = headers(START)
            with disk.open('r+b') as f:
                f.write(first[:6*B])
                f.seek(-5*B, 2)
                f.write(first[6*B:])

            def boot(step):
                vm.fixture(disk, folder)
                c = build.Cpio()
                c.add('sbin/resize2fs', resize)
                c.add('sbin/tune2fs', tune)
                if sizes[6] != START[6]:
                    for name, body in swap_tools.items():
                        c.add('sbin/'+name, body)
                c.add('capacity', phase(sizes, step)+b'\nsync\necho CAPACITY-OK\npoweroff -f\n')
                c.add('TRAILER!!!', mode=0)
                (folder/'lab.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
                args = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
                        '-smp', '2', '-m', '1024', '-display', 'none', '-no-user-config', '-nodefaults',
                        '-nic', 'none', '-monitor', 'none', '-serial', 'stdio', '-no-reboot',
                        '-kernel', build.CACHE/'generic.kernel', '-initrd', 'lab.cpio', '-append',
                        'console=ttyAMA0 panic=1 loglevel=4 noresume kirin_split_lab kirin_capacity_lab rdinit=/capacity',
                        '-drive', 'file=capacity.raw,format=raw,if=none,id=lab',
                        '-device', 'virtio-blk-device,drive=lab,logical_block_size=4096,physical_block_size=4096']
                p = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=150)
                check(not p.returncode and b'CAPACITY-OK' in p.stdout and b'Kernel panic' not in p.stdout,
                      (label, step, p.stdout.split(b'Kernel panic')[0][-1150:]))
                return p.stdout

            boot('seed')
            before = protected(disk, folder, sizes)
            if sizes != START:
                boot('shrink')
                relocate(disk, folder, sizes)
            result = boot('check')
            if sizes == START:
                a, b, c = [[int(k) for k in row.split()[1:]] for row in result.splitlines()
                           if row.startswith(b'SPACE ')]
                check(a == c and a[:2] == b[:2] and b[2]-a[2] == 2828-1131, ('reserve mismatch',a,b,c))
                print('reservation', a,b,c, flush=True)
            check(protected(disk, folder, sizes) == before, 'other partitions changed')
            with disk.open('rb') as f:
                raw = f.read(6*B)
                f.seek(-5*B, 2)
                check(raw+f.read(5*B) == headers(sizes), 'header mismatch')
                for i in (3,4,5,6,8):
                    f.seek(layout(sizes)[i-1][0]*512+1024)
                    sb = f.read(1024)
                    check(sb[56:60] == b'\x53\xef\x01\x00' and
                          struct.unpack_from('<I', sb, 4)[0] == sizes[i-1]*256, 'final size')
            print(label, 'OK, moved', direction(sizes), 'Data MiB', sizes[4], flush=True)


if __name__ == '__main__':
    run()
