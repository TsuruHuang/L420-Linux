"""Offline protocol smoke test with the verified ARM client, no disk or NIC."""
from pathlib import Path
import subprocess
import tempfile

from lab import build, jammy_shape, noble_check
from trial import jammy_fix_build as fix


PROBE = br"""
import ctypes
def test():
    assert os.getpid()==1 and 'kirin_radio_lab' in Path('/proc/cmdline').read_text().split()
    assert b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
    assert os.listdir('/sys/class/net') == ['lo']
    assert not Path('/dev/vda').exists()
    os.umask(0o077)
    HERE.mkdir(mode=0o700)
    folder = HERE/'control'
    folder.mkdir()
    cfg = HERE/'radio.conf'
    control = folder/'lo'
    cfg.write_bytes(b'ctrl_interface='+os.fsencode(folder)+b'\n')
    proc = sp.Popen([WPA+'/wpa_supplicant','-Dnone','-ilo','-c',str(cfg)],
                    env=dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LD_LIBRARY_PATH=WPA,OPENSSL_CONF='/dev/null'),
                    stdin=NULL,stdout=NULL,stderr=NULL,start_new_session=True)
    try:
        for _ in range(100):
            if control.is_socket() or proc.poll() is not None:
                break
            time.sleep(.1)
        print('CONTROL', control.is_socket(), 'EXIT', proc.poll(), flush=True)
        assert control.is_socket()
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
            sock.settimeout(3)
            sock.bind(str(HERE/'query'))
            for request in (b'PING',b'STATUS',b'RECONFIGURE',b'STATUS'):
                sock.sendto(request,str(control))
                data, sender = sock.recvfrom(4096)
                ok = (b'wpa_state=' in data if request==b'STATUS' else
                      data.strip()==(b'PONG' if request==b'PING' else b'OK'))
                print('PROTOCOL',request,ok,sender==str(control),flush=True)
                assert ok and sender==str(control)
    finally:
        stop(proc)
    print('KIRIN-PROTOCOL-PASS',flush=True)
try:
    test()
except Exception as exc:
    print('KIRIN-PROTOCOL-FAIL',type(exc).__name__,getattr(exc,'errno',None),flush=True)
ctypes.CDLL(None).reboot(0x4321fedc)
"""


def run(nearby=False):
    base = fix.previous.original.native.system.home.base()
    entry, files = fix.parts(jammy_shape.config(build.CACHE/'jammy-e1z6_dh6'),base)
    probe = files['radio.py'][1]+PROBE
    if nearby:
        helper = (fix.HERE/'nearby.py').read_bytes().split(b"if __name__")[0]
        probe = probe.replace(b'    finally:\n        stop(proc)\n    print', b"""
        bridge = {'__name__':'bridge'}
        exec("""+repr(helper).encode()+b""",bridge)
        bridge['CONTROL'] = control
        assert bridge['current']() == (None, '')
        assert bridge['request'](b'SCAN_RESULTS').startswith(b'bssid')
        bridge['enterprise_ca'] = lambda: None  # no root store or network in this fixture
        for method, value, expected in [(b'psk', b'0'*64, b'WPA-PSK'),
                                        (b'sae',b'4142434445464748', b'SAE'),
                                        (b'open',b'', b'NONE'), (b'owe',b'', b'OWE'),
                                        (b'peap',b'radius.example.org 4142 4344', b'WPA-EAP')]:
            index = bridge['stage'](b'4142',value,method)
            assert bridge['request'](b'GET_NETWORK '+index+b' key_mgmt') == expected
            bridge['ok'](b'SELECT_NETWORK '+index)
            bridge['ok'](b'REMOVE_NETWORK '+index)
            print('PROTOCOL mode',method,'OK',flush=True)
        print('PROTOCOL nearby OK',flush=True)
    finally:
        stop(proc)
    print""")
    compile(probe,'vendor-protocol','exec')
    cmd = noble_check.command(True)
    build.check('-drive' not in cmd and cmd[cmd.index('-nic')+1]=='none', 'isolation')
    cmd[cmd.index('-append')+1] = 'console=ttyAMA0 loglevel=4 kirin_radio_lab '+fix.FLAGS
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='protocol-') as work:
        folder = Path(work)
        (folder/'lab.cpio').write_bytes(base+fix.pack(entry,{'usr/local/sbin/kirin-system':(0o600,probe)}))
        print('Disposable bytes', (folder/'lab.cpio').stat().st_size,flush=True)
        subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       timeout=110, check=True)
        lines=(folder/'console.log').read_bytes().splitlines()
        for line in lines:
            if line.startswith((b'CONTROL ',b'PROTOCOL ',b'KIRIN-PROTOCOL-')):
                print(line.decode('ascii'))
        build.check(b'KIRIN-PROTOCOL-PASS' in lines,'vendor protocol check')
        if nearby:
            build.check(b'PROTOCOL nearby OK' in lines, 'nearby protocol')


if __name__=='__main__':
    run()
