#!/bin/dash
# Lab only. No fallback to looking for a host disk.
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo LAB-FAILED; /bin/busybox poweroff -f' EXIT
grep -qw noble_desktop_lab /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
grep -qw noresume /proc/cmdline
# The pinned 6.8 ARM64 guest kernel has CONFIG_HIBERNATION unset.
test ! -e /sys/power/resume
test "$(wc -l </proc/swaps)" -eq 1
for driver in autofs4 overlay virtio_dma_buf virtio-gpu virtio_input binfmt_misc; do
    insmod "/$driver.ko"
done
test -c /dev/dri/card0
test -c /dev/input/event0
echo NOBLE-VIRTUAL-SEAT
if grep -qw seat_only /proc/cmdline; then
    trap - EXIT
    exec /bin/busybox poweroff -f
fi
mount -t tmpfs tmpfs /run
mkdir -p /run/base /run/zh /run/rw /run/work /run/lock
if ! grep -qw readback /proc/cmdline; then
    for disk in /dev/vd?; do
        if test "$(blockdev --getro "$disk")" = 1; then
            case "$(blockdev --getsize64 "$disk")" in
                1903902720) mount -t squashfs -o ro "$disk" /run/base ;;
                16433152) mount -t squashfs -o ro "$disk" /run/zh ;;
                *) exit 1 ;;
            esac
        fi
    done
    test "$(findmnt -nro FSTYPE -M /run/base)" = squashfs
    test "$(findmnt -nro FSTYPE -M /run/zh)" = squashfs
    mount -t overlay overlay -o lowerdir=/run/zh:/run/base,upperdir=/run/rw,workdir=/run/work /newroot
    echo NOBLE-LAYERS
fi
if grep -qw noble_storage_lab /proc/cmdline; then
    . /install-test
fi
test -x /newroot/sbin/init
test -x /newroot/usr/sbin/gdm3
if grep -qw readback /proc/cmdline; then
    test "$(cat /newroot/etc/noble-proof)" = installed
    test "$(cat /newroot/home/labuser/document)" = personal
    echo NOBLE-READBACK
else
    configure_user=yes
fi

configure_root() {
cd /newroot
echo noble-lab >etc/hostname
echo '# ephemeral overlay' >etc/fstab
echo '127.0.0.1 localhost noble-lab' >etc/hosts
rm -f etc/machine-id
touch etc/machine-id
mkdir -p etc/systemd/system/graphical.target.wants
for service in wpa_supplicant wpa_supplicant@ wpa_supplicant-nl80211@ wpa_supplicant-wired@ dbus-fi.w1.wpa_supplicant1; do
    /bin/busybox ln -sf /dev/null "etc/systemd/system/$service.service"
done
# Also block direct D-Bus / NetworkManager execution in the disposable upper layer.
test -x usr/sbin/wpa_supplicant
chmod 000 usr/sbin/wpa_supplicant
cat /noble_check.sh >usr/local/sbin/noble-check
chmod 755 usr/local/sbin/noble-check
cat >etc/systemd/system/noble-check.service <<'EOF'
[Unit]
Description=Isolated Ubuntu Desktop test
After=systemd-logind.service
[Service]
ExecStart=/usr/local/sbin/noble-check
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyAMA0
EOF
/bin/busybox ln -s ../noble-check.service etc/systemd/system/graphical.target.wants/noble-check.service
# A throwaway local user, never a real account or a deployed credential.
mount --bind /dev dev
mount -t proc proc proc
/bin/busybox chroot . /usr/sbin/useradd -m -s /bin/bash -c 'Desktop Test' labuser
cat /lab-login | /bin/busybox chroot . /usr/sbin/chpasswd
umount proc
umount dev
cd /
}
if test "${configure_user:-}" = yes; then configure_root; fi
test ! -x /newroot/usr/sbin/wpa_supplicant
test "$(readlink /newroot/etc/systemd/system/wpa_supplicant.service)" = /dev/null
echo NOBLE-HANDOFF
trap - EXIT
exec switch_root /newroot /sbin/init
