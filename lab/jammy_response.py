"""Isolated regression for the separate Jammy responsiveness test."""
import sys

from lab import jammy_l420
from trial import jammy_check_build

CHECKS = b"""
set -x
for unit in systemd-networkd.service systemd-networkd.socket systemd-networkd-wait-online.service \
        dbus-org.freedesktop.network1.service networkd-dispatcher.service NetworkManager-wait-online.service; do
    test "$(systemctl is-enabled "$unit")" = masked
    if systemctl is-active --quiet "$unit"; then exit 1; fi
done
systemctl is-active NetworkManager.service
systemctl is-active kirin-stats.service
test "$(as_user gsettings get org.gnome.desktop.interface enable-animations)" = false
as_user systemctl --user show-environment | grep -x LP_NUM_THREADS=3
as_user systemctl --user show-environment | grep -x GALLIUM_DRIVER=llvmpipe
# Exercise the real form in the GNOME display. Simulate the exact old false
# carrier signal within this test process only. Do not submit or log any data.
as_user systemd-run --user --wait --pipe /usr/bin/python3 -IB - <<'PY'
from pathlib import Path
import runpy
from unittest.mock import patch
app = runpy.run_path('/usr/local/bin/wifi')
state = app['main'].__globals__
flags = []
orig = Path.read_text
def read(path, *args, **kwargs):
    if str(path) == '/sys/class/net/wlan0/carrier':
        return '1'
    return orig(path, *args, **kwargs)
def edit():
    try:
        for field in ('name','password'):
            box = state[field]
            assert box.is_sensitive() and box.get_editable() and box.get_can_focus()
            assert box.get_visibility() == (field == 'name')
            box.emit('insert-at-cursor','abc')
            assert box.get_text() == 'abc'
            box.set_text('')
            flags.append(field)
        assert not state['remember'].is_sensitive()
        flags.append('done')
    finally:
        app['Gtk'].main_quit()
    return False
app['GLib'].timeout_add(1000,edit)
with patch.object(Path,'read_text',read):
    app['main']()
assert flags == ['name','password','done']
PY
echo KIRIN-FORM-EDITABLE
as_user kc
test "$(as_user grep -c 'CPU ' /run/kirin-stats/summary)" = 3
test "$(stat -c %u /run/kirin-stats)" = 0
as_user test ! -w /run/kirin-stats/summary
as_user test ! -w /run/kirin-stats
as_user systemd-run --user --unit=kirin-terminal --wait /usr/bin/gnome-terminal --wait -- /bin/sh -c \
    'kc >/home/ubuntu/kc-result'
grep -q 'Last D:' /home/ubuntu/kc-result
grep -q 'Low at .* MiB available' /home/ubuntu/kc-result
grep -q 'AnonPages .* Shmem .* SUnreclaim .* Cached ' /home/ubuntu/kc-result
grep -q 'OOM 0  RSS ' /home/ubuntu/kc-result
test "$(wc -c </run/kirin-stats/summary)" -lt 2048
echo KIRIN-RESPONSE
set +x
"""

if __name__ == '__main__':
    for case in sys.argv[2:]:
        jammy_l420.run(sys.argv[1], case, jammy_check_build, CHECKS)
