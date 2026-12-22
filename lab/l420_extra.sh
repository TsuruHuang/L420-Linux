# Only on a disposable QEMU disk with no LAN.
set -x
findmnt -nro TARGET,SOURCE -t ext4,overlay
set +x
for tick in $(seq 1 60); do
    if test -S /run/gnome-debug; then break; fi
    sleep 1
done
if ! test -S /run/gnome-debug; then
    journalctl -u kirin-debug.service -n 12 --no-pager
    exit 1
fi
set -x
test "$(cat /home/ubuntu/prior-document)" = earlier
test "$(findmnt -nro SOURCE -M /run/initramfs/storage/holder)" = /dev/vda5
test -S /run/kirin-radio
test -S /run/gnome-debug
test -z "$(ip route show default)"
for n in 1 2 3 4 6 7; do test "$(cat /sys/class/block/vda$n/ro)" = 1; done
if grep -qw readback /proc/cmdline; then
    test "$(cat /home/ubuntu/document)" = personal
    test "$(cat /etc/noble-proof)" = installed
    echo L420-READBACK
fi
ssh-keygen -t ed25519 -q -N '' -f /run/gnome-sshd/host
/usr/local/lib/kirin/sshd -t -f /etc/kirin/debug.conf
/usr/bin/python3 -IB -c 'import runpy; runpy.run_path("/usr/local/bin/wifi")'
set +x
echo L420-GUARDS
