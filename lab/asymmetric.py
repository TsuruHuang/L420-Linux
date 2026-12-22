"""Independent profile for the disposable ARM64 compatibility VM. No device arguments."""
from unittest.mock import patch
import tarfile

from lab import build, oem_compat as base, partition_split
from lab.build import check

SIZES = (300, 1536, 25600, 12288, 377722, 12288, 8192, 49152)
OLD_BLOCKS = 76774144
TARGET_BLOCKS = SIZES[4] * 256
OBSERVED_FREE = 61421322
KERNEL_RESERVE = 4096

# Use the change in filesystem capacity to avoid charging the existing metadata twice.
def project(baseline, grown, percent):
    check(percent in (1,2,5) and 0 < baseline < OLD_BLOCKS
          and 0 < grown-baseline <= TARGET_BLOCKS-OLD_BLOCKS, 'invalid measurement')
    reserved = TARGET_BLOCKS * percent // 100
    return (OBSERVED_FREE + grown - baseline - reserved - KERNEL_RESERVE) / 262144


DATA = b"""
/bin/busybox date -u -s @1767225600 >/dev/null
mke2fs -q -t ext4 -b 4096 -m 5 -N 19193856 -E lazy_itable_init=1,lazy_journal_init=1 /dev/vda5 76774144
measure() {
    mount -t ext4 -o ro,noload /dev/vda5 /host
    stat -f -c "LAB-$1 %S %b %f %a" /host
    umount /host
}
measure START
e2fsck -fp /dev/vda5
resize2fs /dev/vda5
e2fsck -fn /dev/vda5
for p in 5 2 1; do
    tune2fs -r $((96696832*p/100)) /dev/vda5
    measure "GROWN-$p"
done
"""

# Pre-allocate synthetic bulk on both volumes, transfer changed files only.
PAIR = b"""
for n in 3 4; do
    mke2fs -q -t ext4 -b 4096 -m 5 -E lazy_itable_init=1,lazy_journal_init=1 /dev/vda$n
done
mount /dev/vda3 /host
mount /dev/vda4 /newroot
for dir in /host /newroot; do
    fallocate -l FILL_BYTES "$dir/payload"
done
dd if=/dev/urandom of=/host/proof bs=1M count=4 2>/dev/null
echo before >/host/state
(cd /host && sha256sum proof state >/run/proof)
echo stale >/newroot/stale
rsync -axX --delete-after --exclude=/payload /host/ /newroot/
(cd /newroot && sha256sum -c /run/proof)
test ! -e /newroot/stale
stat -f -c 'LAB-STANDBY %S %b %f %a' /newroot
echo after >/host/state
fallocate -l 3221225472 /host/temporary
sync
(cd /newroot && sha256sum -c /run/proof)
test ! -e /newroot/temporary
rsync -axX --delete-after --exclude=/payload /newroot/ /host/
(cd /host && sha256sum -c /run/proof)
test ! -e /host/temporary
fallocate -l 6442450944 /host/growth
if fallocate -l 6442450944 /newroot/growth; then exit 1; fi
echo LAB-LARGER-SOURCE-WONT-FIT
umount /host
umount /newroot
e2fsck -fn /dev/vda3
e2fsck -fn /dev/vda4
echo LAB-PAIR-PASS
"""


def run():
    old_payload = base.payload
    resize = partition_split.assets()
    with tarfile.open(build.inputs.REF / build.inputs.BASE) as src:
        tune = build.get(src,'usr/sbin/tune2fs')

    def augmented(name):
        check(name == 'pair', 'synthetic pair only')
        c = build.Cpio()
        c.add('sbin/resize2fs',resize)
        c.add('sbin/tune2fs',tune)
        c.add('TRAILER!!!',mode=0)
        return bytes(c.raw)+old_payload(name)

    with patch.multiple(base, SIZES=SIZES, PAIR=DATA+PAIR, payload=augmented):
        check(base.parts()[4][1] == TARGET_BLOCKS*8, 'target data size')
        base.run('pair')


if __name__ == '__main__':
    run()
