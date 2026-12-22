# Included only in the QEMU test attachment, never in the deployable image.
test -d /sys/class/net/eth1
/bin/busybox ip link set eth1 up
/bin/busybox ip addr add 192.0.2.1/24 dev eth1
/bin/busybox touch /tmp/leases
/bin/busybox udhcpd -f /test-router.conf &
echo 'Isolated lab router started'
