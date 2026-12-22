#!/bin/sh
# Sole service of the simulated Ubuntu target, called by systemd in the VM.
set -eu
grep -qw kirinlab_simulation /proc/cmdline || exit 90
test -s /run/lab-data || exit 91
data=$(cat /run/lab-data)
test ! -e /run/host/notes.txt
if grep -q " /run/host " /proc/mounts; then exit 92; fi
echo "LAB host_visible=no"
. /etc/os-release
echo "LAB pid1=$(readlink /proc/1/exe) os=$ID release=$VERSION_ID arch=$(uname -m)"
echo "LAB root=$(findmnt -n -o FSTYPE /) version=$(systemctl --version | head -n 1 | cut -d' ' -f2)"
echo "LAB swaps=$(awk 'END {print NR-1}' /proc/swaps) resume=$(cat /sys/power/resume 2>/dev/null || echo unavailable)"
echo "LAB scratch_before=$(test -e /etc/kirin-lab-write && echo present || echo absent)"
if test -e /etc/kirin-lab-write; then
    test "$(cat /etc/kirin-lab-write)" = guest-only
fi
echo guest-only >/etc/kirin-lab-write
test "$(cat /etc/kirin-lab-write)" = guest-only
echo "LAB scratch_write=ok"
sync
if [ "$(findmnt -n -o FSTYPE /)" = ext4 ]; then
    mount -o remount,ro /
    echo "LAB remount=$(findmnt -n -o OPTIONS / | cut -d, -f1)"
fi
for n in 5 7; do
    awk -v n="$n" '{print "LAB io" n "_read=" $3 " io" n "_written=" $7}' "/sys/class/block/$data$n/stat"
done
echo 'LAB result=ubuntu'
sync
systemctl --force --force poweroff
