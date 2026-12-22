section "Packages and kernel source attribution"
dpkg-query -W -f='${Package}\t${Version}\t${source:Package}\t${source:Version}\n' | grep -Ei '^(linux-|lib(egl|drm|gbm|glvnd|gl1|gles|mali|c6|ssl|wayland|seccomp|pam)|systemd|grub|shim|initramfs|deepin-(recovery|elf|backup)|network-manager|bluez|wpasupplicant|firmware|xserver-xorg|mesa|wireplumber|pipewire|sudo)|hisi|huawei|kirin|baltimore|hi11|mali|uos-.*(boot|security|firmware|kernel)'
section "Firmware and user libraries"
du -sh /lib/firmware
find /lib/firmware/ -maxdepth 1 -printf '%f\n' | sort
find /lib/firmware/ /vendor/firmware/ -iname '*hisi*' -o -iname '*hi11*' -o -iname '*bfg*' -o -iname '*mali*' -o -iname '*kirin*'
ls -l /usr/lib/aarch64-linux-gnu/libmali* /usr/lib/aarch64-linux-gnu/libEGL* /usr/lib/aarch64-linux-gnu/libgbm* /usr/lib/aarch64-linux-gnu/libGLES* /usr/lib/libc_secshared* /usr/share/glvnd/egl_vendor.d/
find /lib/firmware/ /vendor/ /system/ -path /vendor/log -prune -o -type f -printf '%p %s\n' | grep -Ei 'hi11|hisi|huawei|kirin|bfg|baltimore|mali|hi6[0-9]{3}|/vendor/'
section "Vendor file identity and ELF NEEDED (no execution)"
for file in /usr/lib/aarch64-linux-gnu/libmali.so.*.*.* /usr/lib/libc_secshared.so /sbin/wpa_supplicant /usr/bin/hciattach /usr/lib/aarch64-linux-gnu/libssl.so.1.1 /usr/lib/aarch64-linux-gnu/libcrypto.so.1.1; do
    [ -r "$file" ] || { echo "Unavailable: $file"; continue; }
    sha256sum "$file"
    dpkg-query -S "$file"
    readelf -d "$file" | grep -E 'NEEDED|SONAME|RPATH|RUNPATH'
done
