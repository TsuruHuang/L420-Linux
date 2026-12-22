#!/bin/bash
set -eu
trap 'echo "Console check failed on line $LINENO. Returning to firmware."; sleep 8' ERR
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export HOME=/home/ubuntu USER=ubuntu LOGNAME=ubuntu LANG=C.UTF-8
cd "$HOME"
. /etc/os-release
test "$(id -u)" = 1000
test "$ID" = ubuntu
manager="$(cat /proc/1/comm)"
case "$manager" in
    systemd|python3) ;;
    *) exit 1 ;;
esac
test "$(findmnt -n -o FSTYPE /)" = tmpfs
test "$(wc -l </proc/swaps)" = 1
if test -f /run/kirin-home-ready; then
    test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
    test "$(stat -c %u /home/ubuntu)" = 1000
    test ! -x /run/kirin-private
else
    test -z "$(awk '$1 ~ "^/dev/(sd|nvme|vd|mmcblk|loop)" {print $1}' /proc/mounts)"
fi
if test "$manager" = python3 && ! test -f /run/kirin-home-ready; then
    echo 'KIRIN INPUT - Press ENTER within 90 seconds or return to UOS.'
    if ! IFS= read -r -t 90 answer; then
        echo 'No keyboard confirmation.'
        exit 3
    fi
fi
printf '\n\n    Ubuntu 24.04 LTS  |  Kirin RAM trial\n\n'
echo "KIRIN READY   $PRETTY_NAME   $(uname -m)   $(uname -r)"
echo "PID 1: $manager   user: $(id -un)   root: tmpfs"
if test -f /run/kirin-home-ready; then
    echo 'KIRIN HOME - /home/ubuntu is persistent. System files are temporary.'
    echo 'Save work and close remote sessions before local exit. Wait for safe shutdown.'
else
    echo 'Local terminal. Files are temporary. Internal data volumes are not mounted.'
fi
echo 'Try:  python3 --version    or    cat /etc/os-release'
echo 'Type exit to reboot. Let the first UOS entry start normally.'
echo
export PS1='ubuntu@kirin:~\$ '
if test "$manager" = python3; then
    printf 1 >&3
    exec 3>&-
fi
exec /bin/bash --noprofile --norc -i
