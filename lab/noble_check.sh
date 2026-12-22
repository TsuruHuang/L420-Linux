#!/bin/sh
# QEMU-only. Verify the real login manager, then a separate user's Ubuntu session.
set -eu
grep -qw noble_desktop_lab /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
diagnose() {
    echo NOBLE-DIAG
    systemctl --failed --no-pager
    systemctl status display-manager --no-pager || :
    loginctl list-sessions
    journalctl -b -p warning -n 35 --no-pager
    echo LAB-FAILED
}
trap diagnose EXIT
test "$(readlink /proc/1/exe)" = /usr/lib/systemd/systemd
if grep -qw noble_storage_lab /proc/cmdline; then
    test "$(findmnt -nro SOURCE -M /)" = '/dev/loop0[/.desktop]'
    test "$(findmnt -nro SOURCE -M /home)" = /dev/loop1
    test -x /run/initramfs/shutdown
else
    test "$(findmnt -n -o FSTYPE /)" = overlay
fi
test ! -x /usr/sbin/wpa_supplicant
test "$(systemctl is-enabled wpa_supplicant.service)" = masked
test "$(wc -l </proc/swaps)" -eq 1
for pkg in ubuntu-desktop-minimal ubuntu-session gdm3 gnome-shell ubuntu-settings \
        gnome-control-center nautilus gnome-terminal gnome-keyring systemd; do
    test "$(dpkg-query -W -f='${db:Status-Status}' "$pkg")" = installed
    dpkg-query -W "$pkg"
done
echo NOBLE-SYSTEMD
wait_shell() {
    for i in $(seq 1 220); do
        if pgrep -u "$1" -x gnome-shell >/dev/null; then return; fi
        if [ "$((i % 20))" = 0 ]; then
            echo "NOBLE-WAIT $1 $i"
            loginctl list-sessions --no-legend
        fi
        sleep 2
    done
    return 1
}
wait_shell gdm
systemctl is-active --quiet display-manager
echo NOBLE-GREETER
wait_shell labuser
id=$(id -u labuser)
sid=$(loginctl show-user labuser -p Display --value)
test -n "$sid"
loginctl show-session "$sid" -p Active -p Type -p Desktop -p Class
test "$(loginctl show-session "$sid" -p Active --value)" = yes
test "$(loginctl show-session "$sid" -p Class --value)" = user
as_user() {
    runuser -u labuser -- env XDG_RUNTIME_DIR="/run/user/$id" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$id/bus" "$@"
}
for i in $(seq 1 90); do
    if as_user systemctl --user is-active --quiet graphical-session.target; then break; fi
    sleep 2
done
as_user systemctl --user is-active graphical-session.target
desktop=$(as_user systemctl --user show-environment | sed -n 's/^XDG_CURRENT_DESKTOP=//p')
echo "NOBLE-SESSION $desktop"
test "$desktop" = ubuntu:GNOME
as_user env XDG_CURRENT_DESKTOP="$desktop" gsettings get org.gnome.desktop.interface gtk-theme
test "$(ls /sys/class/net)" = lo
if pgrep -x wpa_supplicant; then exit 1; fi
if grep -qw first_boot /proc/cmdline; then
    echo installed >/etc/noble-proof
    as_user sh -c 'echo personal >/home/labuser/document'
fi
echo NOBLE-USER
sleep 48
if ! grep -qw noble_storage_lab /proc/cmdline; then
    # Use the actual user's graphical environment, not a substitute display.
    as_user systemd-run --user --collect --unit=lab-worker /usr/bin/sleep 600
    as_user systemd-run --user --collect --unit=lab-files /usr/bin/nautilus --new-window /home/labuser
    await_owner() {
        for i in $(seq 1 75); do
            if as_user busctl --user --no-pager status "$1" >/dev/null 2>&1; then return; fi
            sleep 2
        done
        return 1
    }
    await_owner org.gnome.Nautilus
    echo NOBLE-FILES
    sleep 38
    as_user systemd-run --user --collect --unit=lab-settings /usr/bin/gnome-control-center
    await_owner org.gnome.Settings
    echo NOBLE-SETTINGS
    sleep 38
    loginctl lock-session "$sid"
    for i in $(seq 1 50); do
        if [ "$(loginctl show-session "$sid" -p LockedHint --value)" = yes ]; then break; fi
        sleep 2
    done
    test "$(loginctl show-session "$sid" -p LockedHint --value)" = yes
    as_user systemctl --user is-active --quiet lab-worker.service
    echo NOBLE-LOCKED-WORKER-ACTIVE
    sleep 18
fi
trap - EXIT
echo NOBLE-POWERDOWN
systemctl poweroff
