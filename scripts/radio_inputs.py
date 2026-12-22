"""Inventory L420D network support without changing link state or logging addresses."""
import argparse
import getpass
import re
import sys

from . import collect, inspect_boot


QUERY = r"""
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
test "$(uname -r)" = 5.4.96-arm64-desktop || exit 1
echo RADIO-START
for p in /sys/class/net/wlan0/device/driver /sys/bus/pci/devices/0001:01:00.0/driver; do
    test ! -L "$p" || readlink -f "$p"
    test ! -L "$p/module" || readlink -f "$p/module"
done
awk '{ print "loaded",$1,$4 }' /proc/modules | grep -Ei '110[235x]|wlan|wifi|hcc|conn|^loaded (cfg80211|mac80211) '
find /lib/modules/"$(uname -r)"/ -type f -name '*.ko*' |
    grep -Ei '110[235x]|hisi.*/(wifi|wlan)|hisi/connectivity|/(wifi|wlan)\.ko' | head -100
for m in plat_1105 wifi_1105 wlan_1105 cfg80211; do
    echo "module $m"
    if modinfo "$m" >/dev/null 2>&1; then
        modinfo "$m" | grep -E '^(filename|version|vermagic|firmware|depends|name|signer):'
        file=$(modinfo -n "$m")
        if test -f "$file"; then sha256sum "$file"; dpkg-query -S "$file"; fi
    else
        echo "no modinfo"
    fi
done
dpkg-query -W hw-kv-conn
dpkg-query -L hw-kv-conn | grep -E '^(/vendor/firmware/hi1105/|/vendor/[^/]+\.(sh|ini)$|/lib/modules/.*\.ko|/lib/systemd/.*110)'
grep -nE '^[[:space:]]*(insmod|modprobe|rmmod|if |elif |fi$|else$|HW_|CHIP_|MODULE_|PLAT_|WIFI_)' /vendor/1103start.sh | grep -E '110[235x]|\.ko|insmod|modprobe|rmmod'
grep -E '110[235x]|hisi.*wifi' /etc/modules /etc/modules-load.d/*.conf /lib/modules-load.d/*.conf 2>/dev/null
echo RADIO-END
"""


WIRED = r"""
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
test "$(uname -r)" = 5.4.96-arm64-desktop || exit 1
echo RADIO-START
for p in /sys/class/power_supply/*; do
    if test "$(cat "$p/type" 2>/dev/null)" = Battery; then
        echo "battery $(cat "$p/capacity") $(cat "$p/status")"
    elif test -r "$p/online"; then echo "supply $(cat "$p/online")"; fi
done
for d in r8152 asix ax88179_178a cdc_ether cdc_ncm usbnet; do
    if test -d "/sys/bus/usb/drivers/$d"; then echo "registered $d"; fi
done
for d in /sys/bus/usb/devices/*; do
    test -r "$d/idVendor" && test -r "$d/idProduct" || continue
    printf 'usb %s:%s class=%s usb_mbps=%s\n' "$(cat "$d/idVendor")" "$(cat "$d/idProduct")" "$(cat "$d/bDeviceClass")" "$(cat "$d/speed")"
done
for dev in /sys/class/net/*; do
    test -L "$dev/device" || continue
    case "$(readlink -f "$dev/device/subsystem")" in */usb) ;; *) continue ;; esac
    nic=${dev##*/}
    p=$(readlink -f "$dev/device")/..
    driver=$(readlink -f "$dev/device/driver")
    echo "usbnet $(cat "$p/idVendor"):$(cat "$p/idProduct") driver=${driver##*/}"
    for name in operstate carrier speed duplex; do
        v=$(cat "$dev/$name" 2>/dev/null) || v=unknown
        echo "$name=$v"
    done
    if command -v ip >/dev/null; then
        ip -o -4 addr show dev "$nic" scope global | awk 'END {print "ipv4=" (NR>0?"yes":"no")}'
        ip -4 route show default dev "$nic" | awk 'END {print "default_route=" (NR>0?"yes":"no")}'
    fi
done
echo RADIO-END
"""


LINK_TEST = r"""
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
test "$(uname -r)" = 5.4.96-arm64-desktop || exit 1
echo RADIO-START
for dev in /sys/class/net/*; do
    test -L "$dev/device" || continue
    case "$(readlink -f "$dev/device/subsystem")" in */usb) ;; *) continue ;; esac
    nic=${dev##*/}
    p=$(readlink -f "$dev/device")/..
    test "$(cat "$p/idVendor"):$(cat "$p/idProduct")" = 0bda:8153 || continue
    test "$(cat "$dev/carrier")" = 1 || continue
    gateway=$(ip -4 route show default dev "$nic" | awk '$2=="via" {print $3;exit}')
    case "$gateway" in ''|*[!0-9.]*) continue ;; esac
    echo "RTL8153 gateway detected"
    if ping -4 -n -I "$nic" -c 2 -W 3 "$gateway" >/dev/null 2>&1; then
        echo "usb-bound gateway ping ok"
    else
        echo "gateway ping unconfirmed"
    fi
    ip -4 neigh show to "$gateway" dev "$nic" | awk '$NF=="REACHABLE" {print "usb neighbor reachable"}'
done
echo RADIO-END
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('--password', action='store_true', required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--wired', action='store_true')
    mode.add_argument('--link-test', action='store_true', help='Send two ICMP requests to the router on RTL8153')
    args = parser.parse_args()
    if not sys.stdin.isatty() or not re.fullmatch(r'[a-zA-Z0-9_][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*', args.target):
        parser.error('expected trusted user@host and a terminal')
    run = inspect_boot.command_runner(args.target, getpass.getpass('SSH password: '))
    response = run(LINK_TEST if args.link_test else WIRED if args.wired else QUERY)
    start = response.index(b'RADIO-START\n')
    end = response.index(b'RADIO-END\n', start)
    folder = collect.ROOT / 'logs' / (collect.timestamp() + (
        '-link' if args.link_test else '-wired' if args.wired else '-radio'))
    folder.mkdir(mode=0o700)
    (folder / 'files.log').write_bytes(response[start:end])
    print('Network inventory:', folder.name)
    if args.wired or args.link_test:
        print(response[start:end].decode('ascii', 'replace'))


if __name__ == '__main__':
    main()
