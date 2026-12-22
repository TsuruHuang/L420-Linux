"""Exercise a real DHCP exchange on QEMU's restricted internal network only."""
import sys
from lab import jammy_l420, jammy_fix, jammy_ready
from trial import jammy_lease_build as field
from trial.system_build import replace


class Early(jammy_ready.Guest):
    local_dhcp = True

    @staticmethod
    def radio_fixture(src):
        src = src[:src.index(b'def radio():')] + b"""
def radio():
    assert sorted(os.listdir('/sys/class/net')) == ['lo','wlan0']
    assert not os.path.exists('/preview-ram/image') and not os.path.ismount('/preview-source')
    assert not any(line.startswith(('/dev/vda','overlay ')) for line in open('/proc/mounts'))
    prepare()
    assert not startup
""" + src[src.index(b'    with socket.socket(socket.AF_UNIX) as server:'):]
        src = replace(src,b"'-Dnl80211','-iwlan0'",b"'-Dnone','-ilo'")
        src = replace(src,b"CONTROL = DIRECTORY/'wlan0'",b"CONTROL = DIRECTORY/'lo'")
        return src + br"""

def authenticated(proc, control):
    assert CONFIG.read_bytes()==EMPTY
    assert command(b'PING')==b'PONG'
    assert command(b'GET_NETWORK 0 key_mgmt')==b'WPA-PSK'
    Path('/dev/mock-reconnected').touch(exist_ok=False)
"""


class Guest(Early):
    FLAGS = field.FLAGS
    signature = staticmethod(field.signature)
    parts = staticmethod(field.parts)
    pack = staticmethod(field.pack)
    late_marker = True

    @staticmethod
    def radio_fixture(src):
        return replace(Early.radio_fixture(src), b"    assert CONFIG.read_bytes()==EMPTY",
                       b"    assert not WANT.exists() and not local_address()\n    assert CONFIG.read_bytes()==EMPTY")


class Restart(Guest):
    test_restart = True
    reject_lease = True


CHECKS = jammy_fix.CHECKS + b"""
busctl get-property org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager RebootWatchdogUSec | grep -x 't 0'
systemctl is-active kirin-lease.service
test "$(cat /run/initramfs/run/kirin-ssh/address-result)" = bound
as_user test ! -w /run/initramfs/run/kirin-ssh/address-wanted
test -z "$(ip route show default)"
echo KIRIN-LEASE-VERIFIED
"""

if __name__ == '__main__':
    for case in sys.argv[2:] or ['early']:
        guest = {'early':Early,'restart':Restart}.get(case, Guest)
        jammy_l420.run(sys.argv[1], 'normal' if case in ('early','restart') else case,
                       guest, jammy_fix.CHECKS if guest == Early else CHECKS)
