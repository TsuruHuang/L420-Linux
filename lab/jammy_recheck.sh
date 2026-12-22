# Only in the synthetic QEMU machine, on a disposable COPY of the installed lab file.
grep -qw jammy_copy /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /dev/vd*)" = /dev/vda
test "$(blockdev --getsize64 /dev/vda)" = 9663676416
test "$(blkid -p -s LABEL -o value /dev/vda)" = NobleTestDisk
base=/run/initramfs/host
mkdir -p "$base"
mount -t ext4 -o nodev,nosuid,noexec,noatime /dev/vda "$base"
cd "$base"
test "$(cat notes.txt)" = 'fictional personal data, for testing only'
for f in ubuntu.img home.img; do test -f "$f" && test ! -L "$f"; done
losetup /dev/loop0 ubuntu.img
losetup /dev/loop1 home.img
cd /
mount -t ext4 -o noatime /dev/loop0 /stage
mount --bind /stage/.desktop /newroot
umount /stage
mount -t ext4 -o nodev,nosuid,noatime /dev/loop1 /newroot/home
cd /newroot
grep -qx 'VERSION_ID="22.04"' usr/lib/os-release
test ! -x usr/sbin/wpa_supplicant
test ! -e usr/sbin/policy-rc.d
test ! -e swapfile
test -x usr/sbin/gdm3
mount --bind /dev dev
mount -t proc proc proc
/bin/busybox chroot . /usr/bin/apt-get -q check
audit=$(/bin/busybox chroot . /usr/bin/dpkg --audit)
test -z "$audit"
echo JAMMY-AUDIT-OK
/bin/busybox chroot . /usr/bin/dpkg-query -W ubuntu-desktop systemd libc6 gdm3 gnome-shell
umount proc
umount dev
. /finish
