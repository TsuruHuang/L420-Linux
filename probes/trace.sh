section "Board-specific metadata and graphics"
cat /vendor/Version.txt
for base in /sys/devices/platform/*.mali; do
    [ -d "$base" ] || continue
    ls -1 "$base/"
    for key in gpuinfo gpu_model gpu_id; do [ ! -r "$base/$key" ] || show "$base/$key"; done
done
ls -l /sys/module/plat_1105/drivers/ /sys/module/*1105*/ /sys/module/*mali*/drivers/
grep -Ei '1105|wireless|hi11|connectivity|8168|/ufs/|mali|wifi' /lib/modules/"$(uname -r)"/modules.builtin
section "Vendor provenance"
dpkg-query -W -f='${Package}\t${Version}\n' | grep -Ei '(^hw-|^hw[a-z]|osal|klv|firmware|^gpu-|^arm-|mali|wifi|^lib.*(hisi|hardware)|^oem-|^linux-source|^linux-tools|^uos-dev|^deepin-dev)'
dpkg-query -S /sbin/wpa_supplicant /vendor/1103start.sh /vendor/firmware/hi1105/pilot/wifi_cfg /vendor/etc/cfg_noah_nr_vb.ini /lib/firmware/hifi_6405_imedia150_devkit_hisi.img /vendor/Version.txt
sha256sum /sbin/wpa_supplicant /vendor/firmware/hi1105/pilot/* /vendor/1103start.sh /vendor/etc/cfg_noah_nr_vb.ini /lib/firmware/hifi_6405_imedia150_devkit_hisi.img
grep -E '^[[:space:]]*[^#].*(\\.bin|\\.wdk|/vendor)' /vendor/firmware/hi1105/pilot/*cfg
grep -nE '(/vendor|/system|hciattach|[.]ko|firmware)' /vendor/1103start.sh
grep -srnE '1103start|1105|/vendor/|/dev/hwbt' /etc/init.d /lib/systemd/system /usr/lib/udev/rules.d /etc/udev/rules.d | head -80
systemctl --no-pager show 110x.service -p Id -p LoadState -p ActiveState -p SubState -p UnitFileState -p Result
ls -ld /vendor/lib/modules /vendor/lib/modules/* /sys/module/*1105*
grep -nE 'if |elif |^case|^ *[a-z_]+\)|[.](ko|ini)|^ *exit ' /vendor/1103start.sh
section "Wayland and GBM ABI"
for file in /usr/lib/aarch64-linux-gnu/libmali.so.0.23.0 /usr/lib/aarch64-linux-gnu/libwayland-client.so.0; do
    echo "$file"
    readelf --dyn-syms --wide "$file" | grep -E 'wl_proxy_(ref|unref|get_refcount)|gbm_bo_get_fd|egl(Create|Destroy)Image|mali_buffer_sharing'
    readelf -V "$file" | grep -E 'Name: (GLIBC|GLIBCXX|CXXABI)_' | sort -u
done
strings /usr/lib/aarch64-linux-gnu/libmali.so.0.23.0 | grep -E '^mali_buffer_sharing$|^r23p0'
dpkg-query -L hw-kv-bios-opensource-dec hw-version hw-grub-efi-arm64-signed
section "Kernel package and source hints"
dpkg-query -s "linux-image-$(uname -r)" | grep -E '^(Source|Version|Maintainer|Homepage|Description|Architecture|Package):'
dpkg-query -L "linux-image-$(uname -r)" | grep -E '^/boot/|/doc/|/firmware/'
for f in /usr/share/doc/linux-image-"$(uname -r)"/copyright /usr/share/doc/linux-headers-"$(uname -r)"/copyright; do
    if [ -r "$f" ]; then head -n 18 "$f"; fi
done
find /var/lib/apt/lists -maxdepth 1 -name '*Sources*' -printf 'source-index-present\n'
section "Installed boot logic (not the active GRUB configuration or initrd)"
ls -ld /etc/grub.d/11_deepin_ab_recovery /etc/grub.d/41_custom /usr/share/initramfs-tools/init /usr/share/initramfs-tools/hooks/deepin-fix-init
grep -inE 'roota|rootb|ab_recovery|recovery|backup|menuentry|custom.cfg|grubenv|next_entry' /etc/grub.d/11_deepin_ab_recovery /etc/grub.d/41_custom /etc/grub.d/00_header
grep -nE 'uos_|/sbin/init|run-init|password_pbkdf2|elfverify|ROOT=|resume' /usr/share/initramfs-tools/init /usr/share/initramfs-tools/hooks/deepin-fix-init
sed -n '418,447p' /usr/share/initramfs-tools/init
dpkg-query -W -f='${Package}\t${Version}\n' 'deepin-ab*' 'deepin-recovery*' 'libwayland-client*'
grep -nE '(^[[:space:]]*[^#].*(Rootb|Roota|rootb|roota|BACKUP_UUID))' /usr/libexec/deepin-ab-recovery/*.sh | head -40
efibootmgr -v | awk '/^BootCurrent:/ {current=$2;print} /^BootOrder:/ {print} current && index($1,"Boot" current)==1 {print}'
df -B1 / /data /recovery
ls -ld /recovery/backup
find /recovery/backup -maxdepth 3 -type f -printf '%s\n' | awk '{n++;s+=$1} END {print "visible regular files depth<=3",n+0,"bytes",s+0}'
ls -1 /sys/kernel/security
grep -E '^(ExecStart|Before|After|Condition)' /lib/systemd/system/deepin-elf-verify.service
