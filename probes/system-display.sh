# System profile only. Read public metadata and permissions. Never open input event streams.
set -eu
test -f /run/kirin-system-ready
test "$(id -u)" = 1000
export LC_ALL=C
for d in /dev/dri/card0 /dev/dri/renderD128 /dev/fb0 /dev/mali0 /dev/tty1 /dev/tty2; do
    if test -c "$d"; then
        stat -c '%n mode=%a uid=%u gid=%g' "$d"
        if test -r "$d" && test -w "$d"; then echo 'user read/write allowed'; fi
    else echo "$d absent"; fi
done
for p in /sys/class/graphics/fb0/name /sys/class/graphics/fb0/virtual_size /sys/class/graphics/fb0/bits_per_pixel /sys/class/drm/card0-eDP-1/status /sys/class/drm/card0-eDP-1/modes; do
    if test -r "$p"; then printf '%s ' "$p"; head -1 "$p"; fi
done
for kind in /sys/class/input/event*/device/capabilities/ev; do
    test -f "$kind" || continue
    echo "input capabilities $(cat "$kind")"
done
for d in /dev/input/event*; do
    test -c "$d" || continue
    stat -c 'event mode=%a uid=%u gid=%g' "$d"
done
for name in Xorg Xwayland openbox weston dbus-run-session udevadm; do
    if command -v "$name" >/dev/null; then echo "$name installed"; else echo "$name missing"; fi
done
test ! -d /run/udev/data || echo udev-runtime-present
