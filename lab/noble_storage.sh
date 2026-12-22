#!/bin/dash
# Proof of systemd shutdown on synthetic double-loop storage. Not a machine installer.
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo LAB-FAILED; /bin/busybox poweroff -f' EXIT
grep -qw noble_storage_lab /proc/cmdline
grep -qw noresume /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
test ! -e /sys/power/resume
test "$(wc -l </proc/swaps)" -eq 1
test "$(dd if=/dev/vda bs=512 skip=64 count=1 2>/dev/null | head -c 16)" = KIRIN-LAB-GPT-01
test "$(blockdev --getsize64 /dev/vda5)" = 402653184
test "$(blkid -p -s LABEL -o value /dev/vda5)" = _dde_data
for n in 1 2 3 4 6 7; do blockdev --setro /dev/vda$n; done
mount -t tmpfs tmpfs /run
base=/run/initramfs
mkdir -p "$base"
mount -t tmpfs -o mode=0700 tmpfs "$base"
mkdir "$base/host" "$base/oldroot" "$base/sys" "$base/dev" "$base/proc" "$base/run" "$base/tmp"
cp -a /bin /sbin /lib /usr /etc /shutdown "$base/"
e2fsck -fn /dev/vda5
mount -t ext4 -o nodev,nosuid,noexec,noatime /dev/vda5 "$base/host"
cd "$base/host"
test "$(cat notes.txt)" = 'fictional personal data, for testing only'
test -f ubuntu.img && test ! -L ubuntu.img
if grep -qw first_boot /proc/cmdline; then
    test ! -e home.img && test ! -L home.img
    fallocate -l 32M home.img
    mke2fs -q -t ext4 -b 4096 -L HomeLab -E lazy_itable_init=0,lazy_journal_init=0 home.img
fi
for volume in ubuntu.img home.img; do
    test -f "$volume" && test ! -L "$volume"
    e2fsck -fn "$volume"
done
losetup /dev/loop0 ubuntu.img
losetup /dev/loop1 home.img
cd /
mount -t ext4 -o noatime /dev/loop0 /stage
if grep -qw first_boot /proc/cmdline; then
    mkdir /stage/.desktop
    /bin/busybox mv /stage/* /stage/.desktop/
    cp /service /stage/.desktop/lab-check
fi
mount --bind /stage/.desktop /newroot
umount /stage
mount -t ext4 -o nodev,nosuid,noatime /dev/loop1 /newroot/home
insmod /autofs4.ko
echo STORAGE-HANDOFF
trap - EXIT
exec switch_root /newroot /sbin/init
