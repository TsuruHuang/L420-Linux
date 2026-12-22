"""Test two recovery paths with the real vendor no-driver binary."""
import sys
from lab import jammy_l420, jammy_lease
from trial import jammy_retry_build as field
from trial.system_build import replace


class Guest(jammy_lease.Guest):
    FLAGS = field.FLAGS
    signature = staticmethod(field.signature)
    parts = staticmethod(field.parts)
    pack = staticmethod(field.pack)
    test_restart = False

    @classmethod
    def radio_fixture(cls,src):
        src = jammy_lease.Guest.radio_fixture(src)
        if cls.test_restart:
            setup = b"""    prepare()
    assert not probe(20)
    stop(client)
    assert client.poll() is not None"""
        else:
            setup = b"""    global CONTROL, original_client
    normal = CONTROL
    CONTROL = DIRECTORY/'not-yet'
    prepare()
    assert probe(0).startswith('W3')
    original_client = client
    CONTROL = normal"""
            src = replace(src,b"    assert CONFIG.read_bytes()==EMPTY",
                          b"    assert CONFIG.read_bytes()==EMPTY and client is original_client")
        return replace(src,b'    prepare()\n    assert not startup',setup)


class Restart(Guest):
    test_restart = True
    reject_lease = True


if __name__ == '__main__':
    for case in sys.argv[2:]:
        guest = Restart if case == 'restart' else Guest
        jammy_l420.run(sys.argv[1],'normal' if case=='restart' else case,guest,jammy_lease.CHECKS)
