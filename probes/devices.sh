section "DRM, framebuffer, GPU and panel"
ls -l /dev/dri /dev/fb* /dev/mali* /dev/ion /dev/hisi* /dev/ttyAMA* /dev/hw* /dev/video*
cat /proc/fb
for path in /sys/class/drm/* /sys/class/misc/mali* /sys/class/graphics/fb* /sys/class/backlight/* /sys/class/devfreq/*; do
    [ -e "$path" ] || continue
    readlink -f "$path"
    for attr in device/driver device/of_node; do [ ! -L "$path/$attr" ] || readlink -f "$path/$attr"; done
    for attr in name modes status enabled gpuinfo gpu_model virtual_size max_brightness; do [ ! -r "$path/$attr" ] || show "$path/$attr"; done
done
section "Network and radio devices (no scans or station dumps)"
for path in /sys/class/net/* /sys/class/ieee80211/* /sys/class/bluetooth/* /sys/class/rfkill/*; do
    [ -e "$path" ] || continue
    readlink -f "$path"
    for attr in device/driver device/of_node; do [ ! -L "$path/$attr" ] || readlink -f "$path/$attr"; done
    for attr in type operstate hard soft; do [ ! -r "$path/$attr" ] || show "$path/$attr"; done
done
for unit in NetworkManager wpa_supplicant hciattach bluetooth display-manager deepin-elf-verify; do
    systemctl --no-pager show "$unit.service" -p Id -p LoadState -p ActiveState -p FragmentPath
done
grep -hE '^(ExecStart|After|Requires)=' /lib/systemd/system/hciattach.service /lib/systemd/system/wpa_supplicant.service
ps -eo comm | grep -Ei 'hciattach|bluetooth|wpa|etwork|Xorg|wayland|kwin|lightdm|elf|hisi|bfg'
