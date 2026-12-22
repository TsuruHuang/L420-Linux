from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from lab import home_check, jammy_ready
from scripts import jammy_ready_host as host, trial_host
from trial import jammy_ready_build as ready


class ReadyTests(unittest.TestCase):
    def setUp(self):
        entry = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                 b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(ready.previous.previous.original.native, 'core', return_value=(entry, {})):
            cfg = dict(home_check.SPEC, bytes=1234, sha256='0'*64)
            _, self.old = ready.previous.parts(cfg, b'')
            _, self.new = ready.parts(cfg, b'')
        self.source = self.new['radio.py'][1]

    def test_scope(self):
        self.assertEqual(set(self.new), set(self.old)-{'shutdown'})
        self.assertEqual({k for k in self.new if self.old[k]!=self.new[k]},
                         {'radio.py', 'payload/usr/local/lib/kirin/stats.py'})
        self.assertIn(b'/run/initramfs/radio.py',self.new['payload/usr/local/lib/kirin/stats.py'][1])
        self.assertLess(self.source.index(b'    prepare()'), self.source.index(b'server.bind'))
        for word in (b'GET_NETWORK', b'-Dnone', b'mock-reconnected', b'iw ', b'/usr/sbin/wpa_supplicant'):
            self.assertNotIn(word, self.source)
        self.assertNotIn(b'sp.Popen',self.source[self.source.index(b'def connect('):])
        compile(jammy_ready.Guest.radio_fixture(self.source), 'offline-test', 'exec')

    def test_warm_client(self):
        for failure in ('early','auth','ok'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temp:
                state={}
                with patch.dict(sys.modules, fcntl=MagicMock()):
                    exec(self.source.replace(b"HERE = Path('/run/kirin-ssh')",b'HERE = Path(tempdir)'),
                         state := {'tempdir': temp})
                client, lease = MagicMock(), MagicMock()
                client.poll.return_value = lease.poll.return_value = None
                def request(cmd):
                    if cmd==b'PING':
                        return b'PONG' if failure!='early' else b''
                    self.assertEqual(cmd,b'RECONFIGURE')
                    return b'OK'
                state.update(status=MagicMock(), command=request, local_address=lambda: True,
                             authenticated=MagicMock(return_value='W4' if failure=='auth' else None))
                with patch.object(Path, 'is_socket', return_value=True), patch.object(
                        state['sp'], 'Popen', side_effect=[client,lease]) as start:
                    state['prepare']()
                    self.assertEqual(start.call_count,1 if failure=='early' else 2)
                    self.assertEqual(state['CONFIG'].read_bytes(),state['EMPTY'])
                    result=state['connect'](b'4142',b'c'*64)
                    self.assertEqual(state['CONFIG'].read_bytes(),state['EMPTY'])
                    self.assertTrue(result.startswith(dict(ok='Wi-Fi connected.',early='W3',auth='W4')[failure]))
                    self.assertNotIn('c'*64,str(state['status'].call_args_list))
                    self.assertNotIn('c'*64,str(start.call_args_list))

    def test_menu(self):
        old = (b'menuentry stub {}\n'*7+
               b"menuentry 'Ubuntu 22.04 Audio WiFi RAM' --id 'kirin-audio-wifi' {\n"+
               b"linux /kernel "+b" "*850+ready.FLAGS.encode()+b"\ninitrd /kirin-ubuntu-net.gz /kirin-audio-wifi.gz\n}\n")
        old = b'#'+b' '*(11323-len(old))+b'\n'+old
        with patch.object(host, 'BASELINE', host.sha256(old).hexdigest()):
            new = host.menu(old)
            self.assertTrue(new.startswith(old))
            self.assertEqual(new.count(b'menuentry '), 9)
            with self.assertRaises(ValueError):
                host.menu(new)
        source = trial_host.remote_program('jammy-ready')
        self.assertIn("data.count(b'menuentry ')==9", source)
        self.assertIn('len(new) < 13312', source)
        self.assertNotIn('reboot', source)
