#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
echo "STORAGE-RETURN $1"
trap 'echo LAB-FAILED; cat /proc/mounts; /bin/busybox poweroff -f' EXIT
test "$1" = poweroff
grep -qw noble_storage_lab /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(wc -l </proc/swaps)" -eq 1
outer=/dev/vda5
if grep -qw noble_desktop_lab /proc/cmdline; then outer=/dev/vda; fi
test "$(findmnt -nro SOURCE -M /host)" = "$outer"
test "$(findmnt -nro SOURCE -M /oldroot)" = '/dev/loop0[/.desktop]'
sync
if findmnt -M /oldroot/home >/dev/null; then umount /oldroot/home; fi
# systemd also left copies of proc, sys, dev and run under the outgoing root.
umount --recursive /oldroot
for loop in loop1 loop0; do
    if test -e /sys/block/$loop/loop/backing_file; then losetup -d /dev/$loop; fi
    test ! -e /sys/block/$loop/loop/backing_file
done
for volume in ubuntu.img home.img; do
    e2fsck -fn /host/$volume
done
test "$(cat /host/notes.txt)" = 'fictional personal data, for testing only'
umount /host
e2fsck -fn "$outer"
echo STORAGE-CLEAN
trap - EXIT
exec /bin/busybox poweroff -f
