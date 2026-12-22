#!/bin/bash
# Lab only. The Windows controller supplies a one-run public key and known payload hash.
set -eu
trap 'echo LAB-FAILED line=$LINENO; sleep 2; exit 1' ERR
test "$$" = 1
grep -qw kirin_lab_transfer /proc/cmdline
grep -aq 'linux,dummy-virt' /proc/device-tree/compatible
test "$(findmnt -no FSTYPE /)" = tmpfs
test -z "$(ls /sys/block | grep -E '^(vd|sd|nvme|mmcblk)' || true)"
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
mkdir -p /dev/pts /run/sshd /run/kirin-ssh
mount -t devpts devpts /dev/pts -o gid=5,mode=620
ip link set lo up
ip link set eth0 up
ip addr add 10.0.2.15/24 dev eth0
test -z "$(ip route show default)"
ssh-keygen -q -t ed25519 -C ephemeral-lab -N '' -f /run/kirin-ssh/host
/usr/sbin/sshd -t -f /etc/kirin/ssh-local.conf -o ListenAddress=10.0.2.15
/usr/sbin/sshd -f /etc/kirin/ssh-local.conf -o ListenAddress=10.0.2.15 -E /dev/console
echo LAB-SSH "$(cut -d' ' -f1,2 /run/kirin-ssh/host.pub)"
for n in $(seq 1 150); do
    test ! -f /home/ubuntu/received || break
    sleep 1
done
test -f /home/ubuntu/received
mkdir -m 700 /run/checked
cd /run/checked
install -m 600 /home/ubuntu/wireless.tar data.tar
echo '@HASH@  data.tar' | sha256sum -c -
tar -xf data.tar
sha256sum -c SHA256SUMS
echo LAB-TRANSFER-OK
export DEBIAN_FRONTEND=noninteractive
dpkg -i ./*.deb
test -z "$(dpkg --audit)"
iw --version
rfkill --version
wpa_supplicant -v
echo LAB-OFFLINE-OK
sleep 2
