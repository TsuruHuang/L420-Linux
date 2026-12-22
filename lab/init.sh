#!/bin/dash
# Deliberately limited to a synthetic virt machine with a fixture marker. Never a device installer.
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t sysfs sysfs /sys
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
grep -qw kirinlab_simulation /proc/cmdline || exit 90
grep -q 'linux,dummy-virt' /proc/device-tree/compatible || exit 91
action=
expected=
for word in $(cat /proc/cmdline); do
    case "$word" in
        labcase=*) action=${word#labcase=} ;;
        imagehash=*) expected=${word#imagehash=} ;;
    esac
done
# Fixed guest-only dates avoid backwards timestamps across fixture preparation and tests.
case "$action" in
    seed) day=16 ;;
    corrupt|unclean|full) day=17 ;;
    *) day=18 ;;
esac
/bin/busybox date -u -s "2026-12-$day 00:00:00" >/dev/null
echo "LAB case=$action kernel=$(uname -r)"
end() {
    trap - EXIT
    sync
    if [ -n "$disk" ]; then
        for n in 5 7; do
            awk -v n="$n" '{print "LAB io" n "_read=" $3 " io" n "_written=" $7}' "/sys/class/block/$disk$n/stat"
        done
    fi
    echo "LAB result=$1"
    /bin/busybox reboot -f
    sleep 10
    exit 1
}
disk=
trap 'end unexpected' EXIT
mount -t tmpfs tmpfs /run
mkdir -p /run/blkid /run/host /run/lower /run/cow /run/lock
echo "LAB resume_node=$(cat /sys/power/resume 2>/dev/null || echo unavailable)"
count=0
source=
for entry in /sys/block/vd?; do
    test -d "$entry" || continue
    name=${entry##*/}
    if [ -b "/dev/${name}5" ]; then
        tag=$(dd if="/dev/$name" bs=512 skip=64 count=1 2>/dev/null | head -c 16)
        [ "$tag" = KIRIN-LAB-GPT-01 ] || end wrong-disk
        count=$((count + 1))
        disk=$name
    else
        source=/dev/$name
    fi
done
echo "LAB disks=$count"
[ "$count" = 1 ] || end ambiguous
data=/dev/${disk}5
swap=/dev/${disk}7
[ -b "$swap" ] || end wrong-layout
[ "$(blockdev --getsize64 "$data")" = 402653184 ] || end wrong-size
uuid=11111111-2222-4333-8444-555555555555
image=/run/host/ubuntu.img
dedicated=/dev/${disk}8
ubuntu_id=88888888-2222-4333-8444-555555555555
if [ "$action" = seed ]; then
    [ -b "$source" ] && [ "$(blockdev --getro "$source")" = 1 ] || end missing-payload
    mke2fs -q -F -t ext4 -b 4096 -U "$uuid" -L _dde_data -E lazy_itable_init=0,lazy_journal_init=0 "$data"
    mount -t ext4 "$data" /run/host
    echo 'fictional personal data, for testing only' >/run/host/notes.txt
    echo "LAB notes=$(sha256sum /run/host/notes.txt | cut -d' ' -f1)"
    if [ -b "$dedicated" ]; then
        umount /run/host
        [ "$(blockdev --getsize64 "$dedicated")" = 301989888 ] || end wrong-size
        mke2fs -q -F -t ext4 -b 4096 -U "$ubuntu_id" -L UbuntuLab -E lazy_itable_init=0,lazy_journal_init=0 "$dedicated"
        mount -t ext4 "$dedicated" /stage
        tar -xpf "$source" -C /stage
        test -x /stage/sbin/init
        umount /stage
        end partition-seeded
    fi
    fallocate -l 288M "$image"
    mke2fs -q -F -t ext4 -b 4096 -L UbuntuLab -E lazy_itable_init=0,lazy_journal_init=0 "$image"
    losetup /dev/loop0 "$image"
    mount -t ext4 /dev/loop0 /stage
    tar -xpf "$source" -C /stage
    test -x /stage/sbin/init
    umount /stage
    losetup -d /dev/loop0
    echo "LAB image=$(sha256sum "$image" | cut -d' ' -f1)"
    umount /run/host
    end seeded
fi
if [ "$action" != dedicated ]; then
    [ "$(blkid -p -s UUID -o value "$data")" = "$uuid" ] || end identity
    [ "$(blkid -p -s LABEL -o value "$data")" = _dde_data ] || end identity
fi
if [ "$action" = reference ]; then
    # Reproduce only the observed order from scripts/local and the stock repair policy.
    echo "LAB check=forced-repair"
    e2fsck -fy "$data"
    mount -t ext4 -w "$data" /run/host
    echo "LAB outer=$(findmnt -n -o OPTIONS /run/host | cut -d, -f1)"
    echo "LAB notes=$(sha256sum /run/host/notes.txt | cut -d' ' -f1)"
    test ! -e /run/host/missing.img
    umount /run/host
    end reference-missing
fi
case "$action" in
    corrupt|full|unclean)
        mount -t ext4 "$data" /run/host
        case "$action" in
            corrupt) echo 'damage' | dd of="$image" bs=1 seek=4096 conv=notrunc 2>/dev/null ;;
            full)
                dd if=/dev/zero of=/run/host/filler bs=1048576 2>/run/dd.err || grep -q 'No space left' /run/dd.err
                sync
                if dd if=/dev/zero of=/run/host/tail bs=4096 2>/run/dd.err; then end unexpected; fi
                grep -q 'No space left' /run/dd.err || end unexpected
                echo "LAB allocation=ENOSPC" ;;
            unclean) echo 'pending' >/run/host/pending; end dirty-seeded ;;
        esac
        umount /run/host
        end modified ;;
    observe)
        # Positive control, touches only the fake header. No resume program or sysfs write.
        dd if="$swap" of=/run/header bs=4096 count=1 2>/dev/null
        tail -c 10 /run/header | grep -q S1SUSPEND || end no-marker
        end marker-read ;;
esac
# Validate policy before selecting the Ubuntu image. Never probe swap or run repair here.
noresume=0
for word in $(cat /proc/cmdline); do
    case "$word" in
        noresume) noresume=1 ;;
        resume=*|resume_offset=*|systemd.force-hibernate=*|fsck.mode=force|fsck.repair=yes) end unsafe-options ;;
    esac
done
[ "$noresume" = 1 ] || end no-resume-guard
[ ! -e /conf/conf.d/resume ] || end resume-config
for n in 1 2 3 4 5 6 7; do
    blockdev --setro "/dev/$disk$n"
    [ "$(blockdev --getro "/dev/$disk$n")" = 1 ] || end writable
done
echo "LAB protected=7"
clean() {
    dumpe2fs -h "$1" >/run/fs 2>/dev/null
    grep -q '^Filesystem state: *clean$' /run/fs || end dirty
    if grep -q 'needs_recovery' /run/fs; then end dirty; fi
    echo "LAB free_blocks=$(awk '/^Free blocks:/ {print $3}' /run/fs)"
}
handoff() {
    insmod /autofs4.ko
    echo "$disk" >/run/lab-data
    echo "LAB handoff=systemd"
    trap - EXIT
    exec switch_root /newroot /sbin/init
}
if [ "$action" = dedicated ]; then
    [ -b "$dedicated" ] || end missing-partition
    [ "$(blkid -p -s UUID -o value "$dedicated")" = "$ubuntu_id" ] || end identity
    [ "$(blkid -p -s LABEL -o value "$dedicated")" = UbuntuLab ] || end identity
    clean "$dedicated"
    mount -t ext4 -o rw "$dedicated" /newroot
    handoff
fi
blockdev --setro "/dev/$disk"
test "$(blockdev --getro "/dev/$disk")" = 1
clean "$data"
mount -t ext4 -o ro,noload,nodev,nosuid,noexec "$data" /run/host
echo "LAB data_available_kib=$(/bin/busybox df -Pk /run/host | awk 'END {print $4}')"
echo "LAB outer=$(findmnt -n -o OPTIONS /run/host | cut -d, -f1)"
echo "LAB notes=$(sha256sum /run/host/notes.txt | cut -d' ' -f1)"
if [ "$action" = missing ]; then image=/run/host/missing.img; fi
[ -f "$image" ] && [ ! -L "$image" ] || end missing
[ "$(stat -c %s "$image")" = 301989888 ] || end bad-size
actual=$(sha256sum "$image" | cut -d' ' -f1)
[ -n "$expected" ] && [ "$actual" = "$expected" ] || end damaged
losetup --read-only /dev/loop0 "$image"
test "$(blockdev --getro /dev/loop0)" = 1 || end inner-writable
# The loop device keeps its read-only backing file open, not a browsable UOS tree.
umount -l /run/host
test ! -e /run/host/notes.txt
mount -t ext4 -o ro,noload /dev/loop0 /run/lower
echo "LAB inner=$(findmnt -n -o OPTIONS /run/lower | cut -d, -f1)"
test -x /run/lower/sbin/init
insmod /overlay.ko
mount -t tmpfs -o size=128M tmpfs /run/cow
mkdir /run/cow/upper /run/cow/work
mount -t overlay overlay -o lowerdir=/run/lower,upperdir=/run/cow/upper,workdir=/run/cow/work /newroot
handoff
