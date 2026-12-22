#!/bin/dash
# Runs only in the isolated ARM64 guest. All media are local files made by the lab.
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo LAB-FAILED; /bin/busybox poweroff -f' EXIT
grep -qw jammy_apt_lab /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
grep -qw noresume /proc/cmdline
test ! -e /sys/power/resume
test "$(wc -l </proc/swaps)" -eq 1
/bin/busybox date -u -s "$(cat /lab-clock)" >/dev/null
mount -t tmpfs tmpfs /run

unpack() {
    test "$(blockdev --getro "$1")" = 1
    tar --numeric-owner --xattrs --xattrs-include='security.capability' -xf "$1" -C "$2"
}

if grep -qw plan_only /proc/cmdline; then
    test "$(ls /dev/vd*)" = /dev/vda
    mount -t tmpfs -o size=3900m tmpfs /newroot
    unpack /dev/vda /newroot
else
    . /install-test
fi
cd /newroot
grep -qx 'VERSION_ID="22.04"' usr/lib/os-release
test -x usr/bin/apt-get
mount --bind /dev dev
mount -t proc proc proc
mount -t sysfs sysfs sys
mount -t tmpfs tmpfs run
mkdir -p run/lock var/lib/apt/lists/partial var/cache/apt/archives/partial
rm -f etc/apt/sources.list.d/*.list etc/apt/sources.list.d/*.sources
for suite in jammy jammy-updates jammy-security; do
    echo "deb https://ports.ubuntu.com/ubuntu-ports $suite main restricted universe multiverse"
done >etc/apt/sources.list
export DEBIAN_FRONTEND=noninteractive
rootcmd() { /bin/busybox chroot . "$@"; }
set -- ubuntu-desktop language-pack-zh-hans language-pack-gnome-zh-hans ibus-libpinyin fonts-noto-cjk firefox-
if grep -qw plan_only /proc/cmdline; then
    echo JAMMY-BASE
    rootcmd apt-get -q -y --no-remove --print-uris install "$@" tree
    echo JAMMY-PLAN
    trap - EXIT
    exec /bin/busybox poweroff -f
fi
. /install-packages
