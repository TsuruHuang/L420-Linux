"""Boot GNOME with the field protocol and no NIC. Stub only platform and peers."""
import sys

from lab import jammy_l420, jammy_response
from trial import jammy_fix_build as field


class Guest:
    FLAGS = field.FLAGS
    signature = staticmethod(field.signature)
    parts = staticmethod(field.parts)
    pack = staticmethod(field.pack)

    @staticmethod
    def radio_fixture(source):
        return source[:source.index(b'def radio():')] + b"""
def radio():
    assert sorted(os.listdir('/sys/class/net')) == ['lo']
    assert not os.path.exists('/preview-ram/image') and not os.path.ismount('/preview-source')
    assert not any(line.startswith(('/dev/vda','overlay ')) for line in open('/proc/mounts'))
    sp.Popen = fake_process
""" + source[source.index(b'    with socket.socket(socket.AF_UNIX) as server:'):] + br"""

def fake_process(command, **kwargs):
    class Running:
        def poll(self):
            return None
    if command[0] == WPA+'/wpa_supplicant':
        assert (HERE/'radio.conf').read_bytes().endswith(b'psk='+b'a'*64+b'\n}\n')
        ctrl = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        ctrl.bind(str(HERE/'control/wlan0'))
        def confirm():
            with ctrl:
                for state in (b'ASSOCIATING',b'COMPLETED'):
                    query, path = ctrl.recvfrom(128)
                    assert query == b'STATUS'
                    if state == b'COMPLETED':
                        (HERE/'linked').touch()
                    ctrl.sendto(b'wpa_state='+state+b'\n',path)
        threading.Thread(target=confirm, daemon=True).start()
    else:
        assert command[0] == '/usr/sbin/dhcpcd'
        assert (HERE/'linked').exists() and not (HERE/'radio.conf').exists()
        assert b'nogateway' in (HERE/'wlan-dhcp.conf').read_bytes()
        Path('/dev/mock-reconnected').touch(exist_ok=False)
    return Running()

def local_address():
    return Path('/dev/mock-reconnected').exists()
"""


class RestartGuest(Guest):
    test_restart = True


CHECKS = jammy_response.CHECKS + b"""
grep -x 'Radio W8' /run/kirin-stats/radio
as_user test ! -r /run/initramfs/run/kirin-ssh/radio.conf
as_user test ! -w /run/kirin-stats/radio
grep -x 'Audio ready' /home/ubuntu/kc-result
as_user timeout 5 pactl list short sinks | grep -w auto_null
if as_user pactl list short modules | grep -E 'udev-detect|alsa-card|bluetooth'; then exit 1; fi
if as_user ksound on; then exit 1; fi
as_user ksound off
as_user timeout 5 pactl info >/dev/null
echo KIRIN-AUDIO
echo KIRIN-FIX
"""

if __name__ == '__main__':
    for case in sys.argv[2:]:
        if case == 'restart':
            jammy_l420.run(sys.argv[1], 'normal', RestartGuest, CHECKS)
        else:
            jammy_l420.run(sys.argv[1], case, Guest, CHECKS)
