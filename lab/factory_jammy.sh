#!/bin/dash
# QEMU only. Never packaged with the installed desktop.
set -eux
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo JAMMY-FACTORY-FAIL; poweroff -f' EXIT
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
test "$(blockdev --getsize64 /dev/vda)" = 51539607552
test "$(blockdev --getss /dev/vda)" = 4096
if grep -qw jammy_lab_create /proc/cmdline; then
    test "$(ls /dev/vd*)" = "$(printf '/dev/vda\n/dev/vdb')"
    test "$(blockdev --getro /dev/vdb)" = 1
    test "$(blockdev --getsize64 /dev/vdb)" = 1375035392
    test "$(head -c 14 /dev/vda)" = JAMMY-LAB-ONLY
    mount -t squashfs -o ro /dev/vdb /lower
    grep -qx 'VERSION_ID="22.04"' /lower/usr/lib/os-release
    test -z "$(ls -A /lower/home)"
    test -z "$(awk -F: '$3>=1000 && $3<65534 {print $1}' /lower/etc/passwd)"
    test ! -e /lower/etc/machine-id
    echo JAMMY-CLEAN-SOURCE
    mount --bind /dev /lower/dev
    mount --bind /proc /lower/proc
    /bin/busybox chroot /lower /usr/sbin/mke2fs -q -t ext4 -b 4096 -m 5 -i 32768 \
        -J size=128 -E nodiscard,lazy_itable_init=1,lazy_journal_init=0 /dev/vda
    umount /lower/proc
    umount /lower/dev
    mount -t ext4 /dev/vda /newroot
    mount --bind /newroot /lower/tmp
    mount --bind /lower /lower/mnt
    /bin/busybox chroot /lower /bin/bash -o pipefail -ec '
        tar --one-file-system --numeric-owner --acls --xattrs -C /mnt -cf - . |
        tar --numeric-owner --acls --xattrs --xattrs-include="*" -C /tmp -xpf -
    '
    for entry in proc var/lib/snapd/void; do
        test "$(stat -c %u:%g:%a /lower/$entry)" = "$(stat -c %u:%g:%a /newroot/$entry)"
    done
    umount /lower/mnt
    umount /lower/tmp
    umount /lower
    echo JAMMY-COPIED
    mount --bind /dev /newroot/dev
    mount --bind /proc /newroot/proc
    /bin/busybox chroot /newroot /usr/sbin/useradd -m -u 1000 -G sudo -s /bin/bash ubuntu
    umount /newroot/proc
    umount /newroot/dev
    umount /newroot
else
    grep -qw jammy_lab_verify /proc/cmdline
    test "$(ls /dev/vd*)" = /dev/vda
    test "$(blockdev --getro /dev/vda)" = 1
fi
e2fsck -fn /dev/vda
mount -t ext4 -o ro,noload /dev/vda /newroot
cd /newroot
grep -qx 'VERSION_ID="22.04"' usr/lib/os-release
test -x usr/sbin/gdm3
test -x usr/bin/gnome-shell
test -x usr/lib/systemd/systemd
test ! -x usr/sbin/wpa_supplicant
test "$(ls -A home)" = ubuntu
test "$(stat -c %u home/ubuntu)" = 1000
grep -q '^ubuntu:!' etc/shadow
test ! -e home/ubuntu/.ssh
test ! -e home/ubuntu/.codex
test -z "$(/bin/busybox chroot . /usr/bin/dpkg --audit || echo failed)"
cd /
umount /newroot
echo JAMMY-FACTORY-PASS
trap - EXIT
exec poweroff -f
