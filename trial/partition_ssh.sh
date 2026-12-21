#!/bin/dash
# Foreground only. Use the existing controller key and one host identity per boot.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
case "$#:${1-}" in
    0:|1:--check) ;;
    *) echo 'Usage: kssh [--check]' >&2; exit 2 ;;
esac
if [ "$#" -eq 0 ]; then
    test -t 0 && test -t 1 || { echo 'Open a local terminal.' >&2; exit 1; }
    test -z "${SSH_CONNECTION-}" || exit 1
fi
if [ "$(id -u)" != 0 ]; then exec /usr/bin/sudo -- /usr/local/bin/kssh "$@"; fi
umask 077
grep -qw kirin_partition /proc/cmdline
test "$(cat /etc/kirin/partition-v1)" = jammy-independent-1
test "$(findmnt -nro SOURCE,FSTYPE -M /)" = '/dev/sdd8 ext4'
test "$(findmnt -nro FSTYPE -M /run)" = tmpfs
cd /run/initramfs/etc/kirin
test -s authorized_keys && test -s ssh-local.conf || exit 1
for dir in /run/sshd /run/kirin-ssh /etc/kirin; do
    test ! -L "$dir"
    if [ ! -e "$dir" ]; then
        mode=755
        if [ "$dir" = /run/kirin-ssh ]; then mode=700; fi
        install -d -m "$mode" "$dir"
    fi
    test -d "$dir"
    case "$(stat -c %u:%a "$dir")" in
        0:755|0:700) ;;
        *) echo 'Unexpected directory permissions.' >&2; exit 1 ;;
    esac
done
keys=/etc/kirin/authorized_keys
test ! -L "$keys"
if [ ! -e "$keys" ]; then install -m 644 authorized_keys "$keys"; fi
test -f "$keys"
cmp -s authorized_keys "$keys" || { echo 'Controller key differs. Stopped.' >&2; exit 1; }
host=/run/kirin-ssh/host
test ! -L "$host"
test ! -L "$host.pub"
if [ ! -e "$host" ]; then
    test ! -e "$host.pub"
    ssh-keygen -q -t ed25519 -f "$host" -N '' </dev/null
fi
test -f "$host"
test "$(stat -c %u:%a "$host")" = 0:600
cfg=/run/initramfs/etc/kirin/ssh-local.conf
/usr/sbin/sshd -t -f "$cfg"
if [ "$#" -eq 1 ]; then echo 'SSH configuration OK. No listener started.'; exit 0; fi
echo 'Temporary SSH. Keep this terminal open. Ctrl+C stops listening.'
ssh-keygen -y -P '' -f "$host" | ssh-keygen -lf -
exec /usr/sbin/sshd -De -f "$cfg"
