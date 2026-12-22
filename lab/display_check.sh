#!/bin/bash
set -eu
trap 'grep -E "2160x1440|initial mode" /tmp/x.log 2>/dev/null || true; echo LAB-FAILED line=$LINENO; sleep 5; exit 1' ERR
test "$$" = 1
grep -qw kirin_display_lab /proc/cmdline
grep -aq 'linux,dummy-virt' /proc/device-tree/compatible
test "$(findmnt -no FSTYPE /)" = tmpfs
test -z "$(ls /sys/block | grep -E '^(vd|sd|nvme|mmcblk)' || true)"
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
cd /display-lab
mkdir stage
for item in *.deb; do dpkg-deb -x "$item" stage; done
# Preserve Ubuntu's existing /lib -> usr/lib symlink.
for tree in etc usr lib var; do
    if test -d "stage/$tree"; then cp -a "stage/$tree/." "/$tree/"; fi
done
ldconfig
for driver in drivers/fbdev_drv.so input/libinput_drv.so; do
    ldd "/usr/lib/xorg/modules/$driver" > /tmp/links
    if grep 'not found' /tmp/links; then false; fi
done
echo LAB-X11-LIBRARIES
mkdir -p /etc/X11 /var/lib/xkb /tmp/.X11-unix
chmod 1777 /tmp/.X11-unix
cat > /etc/X11/xorg.conf <<'CONFIG'
Section "ServerFlags"
    Option "AutoAddDevices" "false"
    Option "AutoAddGPU" "false"
    Option "AllowEmptyInput" "true"
EndSection
Section "Device"
    Identifier "simulator"
    Driver "dummy"
    VideoRam 32768
    Option "Monitor-DUMMY0" "panel"
EndSection
Section "Monitor"
    Identifier "panel"
    Option "PreferredMode" "2160x1440"
    HorizSync 20-150
    VertRefresh 40-100
    Modeline "2160x1440" 210.00 2160 2208 2240 2320 1440 1443 1453 1509 +hsync -vsync
EndSection
Section "Screen"
    Identifier "screen"
    Device "simulator"
    Monitor "panel"
    DefaultDepth 24
    SubSection "Display"
        Depth 24
        Virtual 2160 1440
        Modes "2160x1440"
    EndSubSection
EndSection
CONFIG
export DISPLAY=:7 XAUTHORITY=/tmp/auth
touch "$XAUTHORITY"
chmod 600 "$XAUTHORITY"
python3 -c 'import secrets; print("add :7 . "+secrets.token_hex(16))' | xauth -q
chown 1000:1000 "$XAUTHORITY"
/usr/lib/xorg/Xorg :7 -noreset -nolisten tcp -auth "$XAUTHORITY" -extension GLX -logfile /tmp/x.log &
server=$!
for ((i=0;i<100;i++)); do
    test ! -S /tmp/.X11-unix/X7 || break
    kill -0 "$server"
    sleep .2
done
setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs python3 -IB x11_probe.py
kill -TERM "$server"
wait "$server"
echo LAB-X11-CLOSED
sleep 15
