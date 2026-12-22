section "UOS tools and local status"
for tool in uos-activator-cmd uos-activator dde-control-center; do
    command -v "$tool" || echo "$tool not in PATH"
done
dpkg-query -W -f='${Package} ${Version}\n' dde-control-center deepin-elf-verify
python3 -I -B -S -c '
import re, subprocess

def read_status(scope, service, path, interface, fields):
    bus = ["busctl", scope, "--no-pager", "--auto-start=no"]
    # Use a unique owner to prevent activation even if the service exits.
    lookup = ["call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
              "org.freedesktop.DBus", "GetNameOwner", "s", service]
    result = subprocess.run(bus + lookup, stdout=subprocess.PIPE)
    owner = re.fullmatch(rb"s \"(:[0-9]+\.[0-9]+)\"", result.stdout.strip())
    if result.returncode or not owner:
        print(service, "owner unavailable", result.returncode)
        return
    for field, pattern in fields.items():
        cmd = bus + ["get-property", owner[1].decode(), path, interface, field]
        result = subprocess.run(cmd, stdout=subprocess.PIPE)
        value = result.stdout.strip()
        if result.returncode:
            print(field, "query failed", result.returncode)
        elif re.fullmatch(pattern, value):
            print(field, value.decode("ascii"))
        else:
            print(field, "unrecognized format")

# Request only individual status fields, never the activation code or identity.
try:
    read_status("--system", "com.deepin.license", "/com/deepin/license/Info", "com.deepin.license.Info",
                {"AuthorizationState": rb"i -?[0-9]{1,2}", "LicenseState": rb"i -?[0-9]{1,2}",
                 "ValidityEnd": rb"s \"(?:[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}(?: [0-9:]{5,8})?)?\""})
    read_status("--system", "com.deepin.sync.Helper", "/com/deepin/sync/Helper", "com.deepin.sync.Helper",
                {"DeveloperMode": rb"b (?:true|false)"})
    read_status("--user", "com.deepin.deepinid", "/com/deepin/deepinid", "com.deepin.deepinid",
                {"DeviceUnlocked": rb"b (?:true|false)"})
except OSError as error:
    print("busctl", type(error).__name__)
'
