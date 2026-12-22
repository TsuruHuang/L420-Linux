# Sourced in jammy_apt.sh only on the disposable QEMU installation disk.
grep -qw first_boot /proc/cmdline
test "$(findmnt -nro SOURCE -M /newroot)" = '/dev/loop0[/.desktop]'
test "$(findmnt -nro SOURCE -M /newroot/home)" = /dev/loop1
test ! -e usr/sbin/policy-rc.d
echo JAMMY-UNPACK
unpack /dev/vdc var/cache/apt/archives
printf '#!/bin/sh\nexit 101\n' >usr/sbin/policy-rc.d
chmod 755 usr/sbin/policy-rc.d
# /dev is a bind mount of initramfs devtmpfs, hiding directories in the tar.
mkdir -p dev/pts dev/shm
mount -t devpts devpts dev/pts
mount -t tmpfs -o mode=1777 tmpfs dev/shm
for fd in fd stdin stdout stderr; do
    case "$fd" in
        fd) dest=/proc/self/fd ;;
        stdin) dest=/proc/self/fd/0 ;;
        stdout) dest=/proc/self/fd/1 ;;
        stderr) dest=/proc/self/fd/2 ;;
    esac
    /bin/busybox ln -sf "$dest" "dev/$fd"
done
touch etc/cloud/cloud-init.disabled
mkdir -p etc/systemd/system
for unit in wpa_supplicant wpa_supplicant@ wpa_supplicant-nl80211@ wpa_supplicant-wired@ dbus-fi.w1.wpa_supplicant1 mkswap; do
    /bin/busybox ln -sf /dev/null "etc/systemd/system/$unit.service"
done
/bin/busybox ln -sf /dev/null etc/systemd/system/swapfile.swap
echo JAMMY-INSTALL
(
    cd /
    while sleep 30; do
        echo "JAMMY-PROGRESS unpacked $(grep -c '^Unpacking ' /run/install.log) configured $(grep -c '^Setting up ' /run/install.log)"
    done
) &
progress=$!
# No network, package removal, unauthenticated archive or forced dependency changes.
rootcmd apt-get -qy --no-download --no-remove -o Dpkg::Use-Pty=0 install "$@" >/run/install.log 2>&1 || {
    grep -E '(^E:|^dpkg:|error processing|failed)' /run/install.log | tail -n 20
    tail -n 15 /run/install.log
    exit 1
}
kill "$progress"
wait "$progress" || :
rm usr/sbin/policy-rc.d
test -x usr/sbin/gdm3
test -x usr/sbin/wpa_supplicant
chmod 000 usr/sbin/wpa_supplicant
test ! -f swapfile
test ! -e usr/bin/tree
test ! -e usr/sbin/raspi-config
test -f var/cache/apt/archives/tree_*_arm64.deb
rootcmd apt-get -q check
audit=$(rootcmd /usr/bin/dpkg --audit)
test -z "$audit"
echo JAMMY-AUDIT-OK
rootcmd dpkg-query -W ubuntu-desktop systemd libc6 gdm3 gnome-shell language-pack-zh-hans ibus-libpinyin libreoffice-writer
rootcmd dpkg-query -W -f='${db:Status-Status}\n' | grep -cx installed
echo JAMMY-INSTALLED
umount dev/pts
umount dev/shm
umount run
umount sys
umount proc
umount dev
cd /
sync
umount /newroot/home
umount /newroot
losetup -d /dev/loop1
losetup -d /dev/loop0
for vol in ubuntu.img home.img; do e2fsck -fn "/run/initramfs/host/$vol"; done
umount /run/initramfs/host
e2fsck -fn /dev/vda
echo JAMMY-BUILD-CLEAN
trap - EXIT
exec /bin/busybox poweroff -f
