#!/bin/dash
# Only the output device in the offline VM is writable.
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo LAB-FAILED; /bin/busybox poweroff -f' EXIT
grep -qw jammy_export /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
test "$(blockdev --getro /dev/vda)" = 1
test "$(blockdev --getsize64 /dev/vda)" = 9663676416
test "$(blockdev --getsize64 /dev/vdb)" = 4294967296
test "$(head -c 18 /dev/vdb)" = JAMMY-EXPORT-EMPTY
mount -t ext4 -o ro,noload /dev/vda /host
losetup -r /dev/loop0 /host/ubuntu.img
mount -t ext4 -o ro,noload /dev/loop0 /stage
mount --bind /stage/.desktop /newroot
cd /newroot
grep -qx 'VERSION_ID="22.04"' usr/lib/os-release
test -x usr/sbin/gdm3
test ! -x usr/sbin/wpa_supplicant
test ! -e usr/local/sbin/noble-check
test ! -e opt/codex-lab
test -z "$(ls -A home)"
test -z "$(awk -F: '$3 >= 1000 && $3 < 65534 {print $1}' etc/passwd)"
test -z "$(awk -F: '$2 !~ /^[!*]/ {print $1}' etc/shadow)"
mount --bind /dev dev
mount -t proc proc proc
echo JAMMY-PACKING
/bin/busybox chroot . /usr/bin/mksquashfs / /dev/vdb -noappend -comp gzip -b 131072 -processors 4 -no-progress -wildcards -e \
    'dev/*' 'proc/*' 'sys/*' 'run/*' 'tmp/*' 'var/tmp/*' 'var/log/*' 'var/cache/apt/archives/*' \
    'var/lib/cloud/*' 'var/lib/systemd/random-seed' 'var/lib/dbus/machine-id' 'etc/machine-id' \
    'etc/ssh/ssh_host_*' 'root/.ssh' 'etc/ssl/private/*' 'etc/ssl/certs/ssl-cert-snakeoil.pem' \
    'usr/lib/modules/*' 'boot/*' 'root/.bash_history' 'var/lib/apt/lists/*' 'var/lib/NetworkManager/*'
umount proc
umount dev
cd /
umount /newroot
umount /stage
losetup -d /dev/loop0
umount /host
sync
echo JAMMY-EXPORTED
trap - EXIT
exec /bin/busybox poweroff -f
