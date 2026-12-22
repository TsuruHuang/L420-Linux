section "OS, CPU, memory"
cat /etc/os-release /etc/os-version
cat /proc/version
getconf GNU_LIBC_VERSION
getconf PAGESIZE
systemd --version
lscpu
grep -vE '^(Serial|Revision)' /proc/cpuinfo
grep -E '^(MemTotal|MemAvailable|SwapTotal|Hugepagesize|Cma)' /proc/meminfo
section "DMI, frequency and hardware buses"
for key in sys_vendor product_name product_version board_vendor board_name board_version bios_vendor bios_version bios_date; do
    show /sys/class/dmi/id/"$key"
done
for policy in /sys/devices/system/cpu/cpufreq/policy*; do
    show "$policy"/related_cpus "$policy"/cpuinfo_max_freq "$policy"/scaling_driver
done
lspci -nnk
lsusb
grep -E '^(N:|I:)' /proc/bus/input/devices
cat /proc/asound/cards
