"""Use the actual vendor binary with its no-driver backend, in a VM with no NIC."""
import sys
from lab import jammy_l420, jammy_fix
from trial import jammy_ready_build as field
from trial.system_build import replace


class Guest:
    FLAGS = field.FLAGS
    signature = staticmethod(field.signature)
    parts = staticmethod(field.parts)
    pack = staticmethod(field.pack)
    vendor_none = True
    native_exit = True

    @staticmethod
    def radio_fixture(src):
        src = src[:src.index(b'def radio():')] + b"""
def radio():
    assert os.listdir('/sys/class/net') == ['lo']
    assert not os.path.exists('/preview-ram/image') and not os.path.ismount('/preview-source')
    assert not any(line.startswith(('/dev/vda','overlay ')) for line in open('/proc/mounts'))
    prepare()
    assert not startup
""" + src[src.index(b'    with socket.socket(socket.AF_UNIX) as server:'):]
        src = replace(src,b"'-Dnl80211','-iwlan0'",b"'-Dnone','-ilo'")
        src = replace(src,b"CONTROL = DIRECTORY/'wlan0'",b"CONTROL = DIRECTORY/'lo'")
        src = replace(src,src[src.index(b'        lease = sp.Popen('):src.index(b'        startup = None')],
                      b"        assert b'nogateway' in config.read_bytes()\n        lease = client\n")
        return src + br"""

def authenticated(proc, control):
    assert CONFIG.read_bytes()==EMPTY
    assert command(b'PING')==b'PONG'
    assert command(b'GET_NETWORK 0 key_mgmt')==b'WPA-PSK'
    Path('/dev/mock-reconnected').touch(exist_ok=False)

def local_address():
    return Path('/dev/mock-reconnected').exists()
"""


class RestartGuest(Guest):
    test_restart = True


if __name__ == '__main__':
    for case in sys.argv[2:]:
        jammy_l420.run(sys.argv[1], 'normal' if case=='restart' else case,
                       RestartGuest if case=='restart' else Guest, jammy_fix.CHECKS)
