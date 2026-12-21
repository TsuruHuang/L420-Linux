#!/bin/dash
# RAM-only initramfs. No disk probing, resume helpers, vendor settings or network.
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
failed() {
    echo 'KIRIN STOP - could not start Ubuntu. Returning to firmware.'
    sleep 10
    /bin/busybox reboot -f
}
trap failed EXIT
echo 'KIRIN 1/3 - Starting Ubuntu in RAM'
trial=0
safe=0
tty=tty1
terminal=0
for a in $(cat /proc/cmdline); do
    case "$a" in
        kirin_ram_trial) trial=1 ;;
        kirin_terminal) terminal=1 ;;
        noresume) safe=1 ;;
        console=ttyAMA0*) tty=ttyAMA0 ;;
        resume=*|resume_offset=*|systemd.force-hibernate=*|fsck.mode=force|fsck.repair=yes) exit 2 ;;
        root=*) [ "$a" = 'root=/dev/ram0' ] || exit 2 ;;
    esac
done
test "$trial" = 1 && test "$safe" = 1 || exit 2
test -c "/dev/$tty" || exit 3
echo 'KIRIN 2/3 - Unpacking the Ubuntu system'
mount -t tmpfs -o size=1200M,mode=755 tmpfs /newroot
tar --numeric-owner --warning=no-timestamp -xpf /ubuntu.tar -C /newroot
test -x /newroot/sbin/init
sed -i "s|@CONSOLE@|$tty|" /newroot/etc/systemd/system/kirin-console.service
mkdir -p /newroot/run /newroot/dev /newroot/sys /newroot/proc
if [ "$terminal" = 1 ]; then
    echo 'KIRIN 3/3 - Ubuntu direct console'
    trap - EXIT
    exec switch_root /newroot /usr/bin/python3 -I -S -B -u /usr/local/sbin/kirin-init "$tty"
fi
echo 'KIRIN 3/3 - Starting Ubuntu systemd'
trap - EXIT
exec switch_root /newroot /sbin/init
