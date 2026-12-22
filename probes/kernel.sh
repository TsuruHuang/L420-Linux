k=$(uname -r)
section "Build, modules and configs"
ls -ld /lib/modules/"$k" /lib/modules/"$k"/build /lib/modules/"$k"/source /usr/src/* /proc/config.gz /boot/config-"$k"
cat /proc/modules
wc -l /lib/modules/"$k"/modules.builtin /lib/modules/"$k"/modules.dep
grep -Ei 'ufs|hisi|kirin|baltimore|mali|wifi|bluetooth|hi11|huawei|drm|ehci|xhci' /lib/modules/"$k"/modules.builtin /lib/modules/"$k"/modules.dep
ls /sys/module
section "Device tree and driver binding"
ls -ld /sys/firmware/fdt /sys/firmware/acpi /proc/device-tree
python3 -B -c '
import os
from pathlib import Path
dt=Path("/sys/firmware/devicetree/base")
for entry in ["model","compatible","chosen/stdout-path","hisilicon,boardid"]:
    p=dt/entry
    if p.is_file():
        b=p.read_bytes()
        print(entry, repr(b[:200]))
for d,_,names in os.walk(str(dt)):
    if "compatible" not in names:
        continue
    p=Path(d)
    try:
        read=lambda key: (p/key).read_bytes().rstrip(b"\0").replace(b"\0",b",").decode("ascii","replace")
        print("DT", str(p.relative_to(dt)), read("compatible"), read("status") if "status" in names else "-")
    except OSError as e:
        print(e)
for dev in sorted(Path("/sys/bus").glob("*/devices/*")):
    drv=dev/"driver"
    if drv.is_symlink():
        module=drv/"module"
        print("BIND",dev.parent.parent.name,dev.name,drv.resolve().name,module.resolve().name if module.is_symlink() else "-",os.path.realpath(str(dev/"of_node")).replace(str(dt),"") if (dev/"of_node").is_symlink() else "-")
'
section "Kernel configuration"
if [ -r /proc/config.gz ]; then
    gzip -dc /proc/config.gz
else
    for file in /boot/config-"$k" /lib/modules/"$k"/build/.config /usr/src/linux-headers-"$k"/.config /lib/modules/"$k"/build/include/config/auto.conf; do
        if [ -r "$file" ]; then echo "from $file"; cat "$file"; break; fi
        echo "Unavailable: $file"
    done
fi
