# Only sourced by noble_init.sh in QEMU. A file newly created by this test is
# the only writable drive. The second boot does not receive either ISO layer.
grep -q linux,dummy-virt /proc/device-tree/compatible
grep -qw noble_desktop_lab /proc/cmdline
grep -qw noble_storage_lab /proc/cmdline
test "$(blockdev --getro /dev/vda)" = 0
test "$(blockdev --getsize64 /dev/vda)" = 9663676416
base=/run/initramfs
mkdir -p "$base"
mount -t tmpfs -o mode=0700 tmpfs "$base"
mkdir "$base/host" "$base/oldroot" "$base/sys" "$base/dev" "$base/proc" "$base/run" "$base/tmp"
cp -a /bin /sbin /lib /usr /etc /shutdown "$base/"
if grep -qw first_boot /proc/cmdline; then
    test "$(head -c 19 /dev/vda)" = NOBLE-LAB-ONLY-DISK
    mke2fs -q -t ext4 -L NobleTestDisk -b 4096 -E lazy_itable_init=0,lazy_journal_init=0,nodiscard /dev/vda
fi
test "$(blkid -p -s LABEL -o value /dev/vda)" = NobleTestDisk
e2fsck -fn /dev/vda
mount -t ext4 -o nodev,nosuid,noexec,noatime /dev/vda "$base/host"
cd "$base/host"
if grep -qw first_boot /proc/cmdline; then
    test ! -e ubuntu.img && test ! -e home.img
    echo 'fictional personal data, for testing only' >notes.txt
    fallocate -l 7G ubuntu.img
    fallocate -l 512M home.img
    for vol in ubuntu.img home.img; do
        mke2fs -q -t ext4 -b 4096 -E lazy_itable_init=0,lazy_journal_init=0,nodiscard "$vol"
    done
fi
for vol in ubuntu.img home.img; do
    test -f "$vol" && test ! -L "$vol"
    e2fsck -fn "$vol"
done
losetup /dev/loop0 ubuntu.img
losetup /dev/loop1 home.img
cd /
mount -t ext4 -o noatime /dev/loop0 /stage
if grep -qw first_boot /proc/cmdline; then
    mkdir /stage/.desktop
    mount --bind /stage/.desktop /newroot/mnt
    echo NOBLE-COPY
    # GNU cp from the signed installation source preserves capabilities and ownership.
    /bin/busybox chroot /newroot /bin/bash -ec '
        shopt -s dotglob
        files=()
        for item in /*; do
            if [[ $item != /mnt ]]; then files+=("$item"); fi
        done
        /usr/bin/cp -ax -- "${files[@]}" /mnt/
        mkdir /mnt/mnt
    '
    umount /newroot/mnt
    umount /newroot
    umount /run/zh
    umount /run/base
    sync
    echo NOBLE-COPIED
fi
mount --bind /stage/.desktop /newroot
umount /stage
mount -t ext4 -o nodev,nosuid,noatime /dev/loop1 /newroot/home
