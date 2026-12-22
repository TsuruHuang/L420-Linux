section "Block and mount topology"
lsblk -b -o NAME,MAJ:MIN,TYPE,SIZE,RO,MODEL,FSTYPE,LABEL,PARTLABEL,UUID,PARTUUID,MOUNTPOINT
findmnt -rn -o SOURCE,TARGET,FSTYPE,OPTIONS -t ext4,vfat,overlay,efivarfs,securityfs,cgroup,cgroup2
awk '!/^($|#)/ && ($1 ~ /^(UUID=|PARTUUID=|LABEL=|\/dev\/|\/data\/)/) {print $1,$2,$3}' /etc/fstab
cat /proc/swaps
for d in /sys/block/sd*; do readlink -f "$d"; show "$d"/device/vendor "$d"/device/model "$d"/device/rev; done
section "EFI, kernel command line, GRUB and recovery"
cat /proc/cmdline
show /sys/firmware/efi/fw_platform_size
ls -ld /boot /boot/grub /boot/efi /boot/grub/grub.cfg /recovery /sys/firmware/efi/efivars
ls -A /boot /boot/efi/EFI /recovery
grep -E '^(GRUB_DEFAULT|GRUB_TIMEOUT|GRUB_DISABLE_OS_PROBER|GRUB_CMDLINE_LINUX)' /etc/default/grub
grep -E '^[[:space:]]*(menuentry |linux[[:space:]]|initrd[[:space:]]|devicetree |source .*custom.cfg|load_env|save_env)' /boot/grub/grub.cfg
ls /etc/grub.d
ls /usr/share/initramfs-tools/scripts /usr/share/initramfs-tools/hooks
grep -rnsE 'uos_config_init|elfverify|password_pbkdf2|Rootb' /usr/share/initramfs-tools/scripts /etc/initramfs-tools/scripts
efibootmgr
mokutil --sb-state
for file in /sys/firmware/efi/efivars/SecureBoot-* /sys/firmware/efi/efivars/SetupMode-*; do
    if [ -r "$file" ]; then echo "$file"; od -An -j4 -N1 -tu1 "$file"; fi
done
