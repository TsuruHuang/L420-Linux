section "Board and current root"
cat /sys/class/dmi/id/product_name /sys/class/dmi/id/board_name
lsblk -bnro NAME,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT | awk '$1 ~ /^sd[a-z][0-9]*$/ && ($2=="disk" || $5 ~ /^(EFI|Boot|Roota|Rootb|_dde_data|Backup|SWAP)$/)'
findmnt -rn -o TARGET,SOURCE,FSTYPE,OPTIONS -t ext4,vfat
df -B1 / /data /recovery
for vol in Roota Rootb _dde_data Boot EFI Backup; do
    dev=$(readlink -e "/dev/disk/by-label/$vol") || continue
    test -b "$dev" || continue
    printf '%s=%s ' "$vol" "$dev"
    if [ -r "$dev" ]; then echo readable; else echo no-raw-access; fi
done
for p in /boot /boot/grub/grub.cfg /boot/grub/grubenv /sys/firmware/fdt; do
    if [ -r "$p" ]; then echo "readable $p"; else echo "not readable $p"; fi
done
section "Main disk geometry in 512-byte sectors"
disk=$(lsblk -ndo PKNAME "$(findmnt -rn -o SOURCE /)")
case "$disk" in
sd[a-z])
    echo "root parent $disk"
    show "/sys/class/block/$disk/size"
    for part in /sys/class/block/"$disk"[0-9]*; do
        echo "sectors ${part##*/} $(cat "$part/start") $(cat "$part/size")"
    done
    ;;
esac
section "Boot filesystem support"
gzip -dc /proc/config.gz | grep -E '^(CONFIG_(BLK_DEV_LOOP|EXT4_FS|SCSI_HUFS|BLK_DEV_INITRD|RD_GZIP|OVERLAY_FS)=|# CONFIG_(BLK_DEV_LOOP|EXT4_FS) )'
grep -nE '(loop=|loopfstype|losetup|mountroot|local_mount_root|local_(top|bottom|premount)|^BOOT=|^MODULES=|^COMPRESS=|rootflags=|switch_root|/sbin/init)' /usr/share/initramfs-tools/init /usr/share/initramfs-tools/scripts/local /usr/share/initramfs-tools/scripts/functions /etc/initramfs-tools/initramfs.conf
grep -rlE 'losetup|loopfstype|loopback|loop=' /usr/share/initramfs-tools/scripts /etc/initramfs-tools/scripts /usr/share/initramfs-tools/hooks
section "A/B package integration"
dpkg-query -W -f='${Package} ${Version}\n' 'deepin-ab*' 'deepin-recovery*' 'deepin-*backup*' 'deepin-*restore*' 'deepin-*upgrade*'
dpkg-query -L deepin-ab-recovery | grep -Ev '/(locale|doc|icons|polkit-1)/'
ls -ld /etc/*recovery* /etc/*backup* /var/lib/*recovery* /var/lib/*backup* /usr/libexec/deepin-ab-recovery
grep -nEi 'root[ab]|backup|restore|rootfs|boot=|/dev/|fstab|uuid|partlabel' /usr/libexec/deepin-ab-recovery/*.sh /var/lib/dpkg/info/deepin-ab-recovery.postinst | head -100
grep -rilE 'deepin-ab-recovery|deepin_ab_recovery|rootb([^a-zA-Z]|$)' /etc/grub.d /etc/apt/apt.conf.d /etc/dpkg/dpkg.cfg.d /lib/systemd/system /usr/share/initramfs-tools /etc/initramfs-tools /usr/lib/udev/rules.d /etc/udev/rules.d
section "Registered services (no activation)"
systemctl --no-pager --no-legend list-unit-files | grep -Ei 'recovery|backup|ab-restore|developer|elf-verify|license|sysinfo'
busctl --system --no-pager list | awk 'tolower($1) ~ /deepin|uniontech|uos/ && tolower($1) ~ /license|info|developer|recovery|verify|security|backup|daemon$/ {print $1, ($2=="-"?"inactive":"running")}'
section "Backup directory metadata only"
find /recovery/backup -maxdepth 1 -type f -printf '%s %f\n' | awk '{ext=$NF; sub(/^.*[.]/,"",ext); if (ext !~ /^(img|json|ini|txt|log|efi|cfg|xz|gz|zst|tar|md5|sha256|squashfs|xml|info|bak|partclone)$/) ext="other"; print "recovery-file",ext,$1}'
section "A/B references mapped to labels without copying UUIDs"
ls -ld /etc/deepin/ab-recovery* /etc/default/grub.d/12_deepin_ab_recovery.cfg
python3 -B -c '
from pathlib import Path
import json,re
labels={}
for name in ("Roota","Rootb","_dde_data","Backup","Boot","EFI"):
    dev=Path("/dev/disk/by-label")/name
    if dev.is_symlink():
        labels[dev.resolve()]=name
def describe(value):
    if isinstance(value,bool) or value is None:
        return str(value)
    if not isinstance(value,str):
        return "other"
    if not value:
        return "empty"
    ident=value.split("=")[-1]
    if not re.fullmatch("[a-zA-Z0-9_-]+",ident):
        return "set"
    for directory in ("by-uuid","by-partuuid","by-label"):
        p=Path("/dev/disk")/directory/ident
        if p.is_symlink() and p.resolve() in labels:
            return labels[p.resolve()]
    return "set"
try:
    obj=json.loads(Path("/etc/deepin/ab-recovery.json").read_text())
    for name,value in obj.items():
        if re.fullmatch("[A-Za-z0-9_-]{1,48}",name):
            print("ab-config",name,describe(value))
except (OSError,ValueError,AttributeError) as exc:
    print("ab-config unavailable",type(exc).__name__)
'
grep -nEi 'json|backup|rootb|roota' /etc/default/grub.d/12_deepin_ab_recovery.cfg /etc/udev/rules.d/80-udisks-installer.rules | sed -E 's/[0-9a-fA-F-]{36}/[ID]/g'
section "Local boot path and host mount ownership (template text only)"
sha256sum /usr/share/initramfs-tools/init /usr/share/initramfs-tools/scripts/local
sed -n '129,140p;334,348p;418,447p' /usr/share/initramfs-tools/init
sed -n '180,263p' /usr/share/initramfs-tools/scripts/local
grep -nrE '(/host|LOOP(FSTYPE|FLAGS)?[^a-zA-Z_]|losetup)' /usr/share/initramfs-tools/scripts /usr/share/initramfs-tools/hooks /usr/share/initramfs-tools/init /usr/share/initramfs-tools/hook-functions /etc/initramfs-tools/scripts /etc/initramfs-tools/hooks | head -80
section "Host volume checks and tool provisioning (template text only)"
grep -nE 'fsck|^checkfs|^_checkfs|^forcefsck|^fastboot' /usr/share/initramfs-tools/scripts/functions /usr/share/initramfs-tools/init /usr/share/initramfs-tools/scripts/local
grep -nE 'losetup|^exit|^if |^fi|^else|^case |^esac|^[[:space:]]+exit ' /usr/share/initramfs-tools/hooks/live
ls -l /sbin/losetup /bin/busybox /bin/live-boot /usr/share/initramfs-tools/hooks/live
section "Developer mode indicators (running services only)"
dpkg-query -L deepin-elf-verify | grep -E '/(bin|sbin|dbus-1)/'
busctl --system --auto-start=no --no-pager tree com.deepin.daemon.ACL | grep -Ei 'acl|develop|devmode'
for obj in /com/deepin/daemon/ACL /com/deepin/daemon/ACL/ELF; do
    busctl --system --auto-start=no --no-pager introspect com.deepin.daemon.ACL "$obj" | awk '$2=="property" && tolower($1) ~ /devmode|develop/ && $3=="b" {print "boolean",$1,$4; next} tolower($1) ~ /devmode|develop/ {print $1,$2,$3}'
done
