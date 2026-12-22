# Runs inside the isolated VM, after a password login to GNOME.
grep -qw kirin_jammy_login /proc/cmdline
test "$(loginctl show-session "$sid" -p Type --value)" = x11
as_user timeout 15 pactl list short sinks | grep -qw auto_null
echo JAMMY-VIRTUAL-AUDIO
as_user timeout 90 python3 -IB - <<'PY'
from pathlib import Path
import runpy

wifi = runpy.run_path('/usr/local/bin/wifi')
record = '6c6162 ' + 'a'*64
def saved():
    return wifi['Secret'].password_lookup_sync(wifi['schema'], wifi['attrs'], None)

if 'first_boot' in Path('/proc/cmdline').read_text().split():
    assert saved() is None
    results = []
    wifi['GLib'].idle_add = lambda callback, text: results.append(text)
    wifi['submit'](record, True)
    assert results == ['Wi-Fi connected.']
# On the second boot, only GNOME autostart can submit the saved network.
assert saved() == record
keyring = Path.home()/'.local/share/keyrings/login.keyring'
assert keyring.stat().st_size > 0 and record.encode() not in keyring.read_bytes()
PY
echo JAMMY-KEYRING
for attempt in $(seq 1 60); do
    if grep -qx W8 /run/radio-status; then break; fi
    sleep 1
done
grep -qx W8 /run/radio-status
test -e /dev/mock-reconnected
test "$(cat /run/initramfs/run/kirin-ssh/address-result)" = bound
test -z "$(ip route show default)"
ip -4 -o addr show dev wlan0 | grep -q 'inet 10\.0\.2\.15/24 '
if grep -qw first_boot /proc/cmdline; then
    echo JAMMY-SAVED-LAN
else
    echo JAMMY-AUTO-LAN
fi
