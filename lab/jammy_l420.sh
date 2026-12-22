#!/bin/sh
set -eu
grep -qw jammy_l420_lab /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
failure() {
    systemctl --failed --no-pager
    loginctl list-sessions
    journalctl -b -u gdm.service -n 10 --no-pager
    echo LAB-FAILED
}
trap failure EXIT
set -x
test "$(findmnt -nro FSTYPE -M /)" = overlay
test "$(readlink /proc/1/exe)" = /usr/lib/systemd/systemd
test "$(wc -l </proc/swaps)" -eq 1
test ! -e /swapfile
test ! -e /run/initramfs/preview-source/root
test -x /run/initramfs/shutdown
test -S /run/kirin-radio
test ! -x /sbin/wpa_supplicant
test "$(id -u ubuntu)" = 1000
test "$(passwd -S ubuntu | cut -d' ' -f2)" = L
dpkg-query -W systemd | grep -F 249.11-0ubuntu3.23
dpkg-query -s ubuntu-desktop | grep -x 'Status: install ok installed'
for node in vda vda1 vda2 vda3 vda4 vda5 vda6 vda7; do
    test "$(cat /sys/class/block/$node/ro)" = 1
done
for unit in wpa_supplicant.service ssh.service ssh.socket udisks2.service fwupd.service \
        sleep.target swap.target apt-daily.timer; do
    test "$(systemctl is-enabled "$unit")" = masked
done
set +x
echo KIRIN-GUARDS
for tick in $(seq 1 190); do
    if pgrep -u ubuntu -x gnome-shell >/dev/null; then break; fi
    sleep 2
done
as_user() {
    runuser -u ubuntu -- env XDG_RUNTIME_DIR=/run/user/1000 \
        DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus "$@"
}
sid=$(loginctl show-user ubuntu -p Display --value)
test -n "$sid"
loginctl show-session "$sid" -p Active -p Type -p Class
test "$(loginctl show-session "$sid" -p Type --value)" = x11
test "$(loginctl show-session "$sid" -p Active --value)" = yes
for tick in $(seq 1 90); do
    if as_user systemctl --user is-active --quiet graphical-session.target; then break; fi
    sleep 2
done
as_user systemctl --user is-active graphical-session.target
as_user systemctl --user show-environment | grep -x XDG_CURRENT_DESKTOP=ubuntu:GNOME
as_user systemctl --user show-environment | grep -x LIBGL_ALWAYS_SOFTWARE=1
test ! -e /home/ubuntu/document
as_user sh -c 'echo volatile > /home/ubuntu/document'
test "$(cat /home/ubuntu/document)" = volatile
echo KIRIN-GNOME
as_user python3 -IB - <<'PY'
import runpy
app = runpy.run_path('/usr/local/bin/wifi')
observed = []
app['GLib'].idle_add = lambda callback, text: observed.append(text)
app['submit']('6c6162 '+'a'*64, False)
assert observed == ['Wi-Fi connected.'], observed
PY
test -e /dev/mock-reconnected
test -z "$(ip route show default)"
test "$(ls /sys/class/net)" = lo
if pgrep -x wpa_supplicant; then exit 1; fi
if pgrep -x sshd; then exit 1; fi
echo KIRIN-RADIO-SIM
as_user systemd-run --user --unit=wifi-ui /usr/local/bin/wifi
sleep 35
as_user systemctl --user is-active wifi-ui.service
test "$(wc -l </proc/swaps)" -eq 1
systemctl --failed --no-pager
echo KIRIN-UI
sleep 22
trap - EXIT
echo KIRIN-POWERDOWN
systemctl poweroff
