from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from lab import home_check, jammy_fix
from scripts import jammy_fix_host as host, trial_host
from trial import jammy_fix_build as fix


class JammyFixTests(unittest.TestCase):
    def setUp(self):
        entry = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                 b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(fix.previous.original.native, 'core', return_value=(entry, {})):
            cfg = dict(home_check.SPEC, bytes=1234, sha256='0'*64)
            _, self.old = fix.previous.parts(cfg, b'')
            _, self.new = fix.parts(cfg, b'')
        self.source = self.new['radio.py'][1]
        self.radio = {}
        with patch.dict(sys.modules, fcntl=MagicMock()):
            exec(self.source, self.radio)

    def test_overlay_scope(self):
        for name in self.old:
            if name not in ('radio.py', 'shutdown', 'payload/usr/local/bin/wifi', 'payload/usr/local/bin/kc',
                            'payload/usr/local/lib/kirin/stats.py'):
                self.assertEqual(self.old[name], self.new[name])
        audio = self.new['payload/etc/pulse/default.pa'][1]
        shutdown = self.new['shutdown'][1]
        self.assertIn(b'reset_console()', shutdown)
        self.assertIn(b'termios.tcflush(', shutdown)
        self.assertIn(b"console.read(1) in (b'\\n',b'\\r')", shutdown)
        self.assertIn(b"cmd('umount','--recursive','/oldroot')", shutdown)
        self.assertIn(b'module-native-protocol-unix', audio)
        self.assertNotIn(b'udev-detect', audio)
        self.assertIn(b'tsched=0', self.new['payload/usr/local/bin/ksound'][1])
        self.assertIn(b'uid != 1000', self.source)
        self.assertIn(b'nogateway', self.source)
        for term in (b'/carrier', b'iw ', b'/usr/sbin/wpa_supplicant', b'fake_process',
                     b'sshd', b'/dev/mock-reconnected'):
            self.assertNotIn(term, self.source)
        compile(jammy_fix.Guest.radio_fixture(self.source), 'mock-radio', 'exec')

    def test_address(self):
        with tempfile.TemporaryDirectory() as folder:
            controller = Path(folder)/'ctrl'
            self.radio['CLIENT'] = controller
            for host_ip, local, expected in [('10.1.1.4','10.1.1.10',True),
                                              ('10.1.1.4','10.1.2.4',False),
                                              ('192.0.2.4','192.0.2.8',False)]:
                controller.write_text(host_ip)
                self.radio['fcntl'].ioctl.side_effect = [
                    b' '*20+socket.inet_aton(addr) for addr in (local, '255.255.255.0')]
                with patch.object(socket,'socket'):
                    self.assertEqual(self.radio['local_address'](), expected)

    def test_auth_and_lease_failures(self):
        for failure, expected in [('link','W4'), ('lease','W5'), ('address','W6'), ('ok','Wi-Fi connected.')]:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temp:
                radio = self.radio
                first, second = MagicMock(), MagicMock()
                first.poll.return_value = None
                second.poll.return_value = 1 if failure=='lease' else None
                radio.update(HERE=Path(temp), authenticated=MagicMock(return_value='W4' if failure=='link' else None),
                             status=MagicMock(), time=MagicMock(), local_address=lambda: failure=='ok')
                with patch.object(radio['sp'], 'Popen', side_effect=[first,second]) as start:
                    result = radio['connect'](b'6162', b'c'*64)
                self.assertTrue(result.startswith(expected))
                self.assertFalse((Path(temp)/'radio.conf').exists())
                self.assertEqual(start.call_count, 1 if failure=='link' else 2)
                self.assertEqual(first.terminate.called, failure!='ok')
                self.assertEqual(second.terminate.called, failure=='address')
                self.assertNotIn('6162', str(radio['status'].call_args_list))
                self.assertNotIn('c'*64, str(start.call_args_list))

    @patch.object(socket, 'AF_UNIX', 1, create=True)
    def test_vendor_status_must_match_sender_and_complete_line(self):
        with tempfile.TemporaryDirectory() as folder:
            here = Path(folder)
            ctrl = here/'wlan0'
            proc = MagicMock()
            proc.poll.return_value = None
            for state, sender, expect in [(b'wpa_state=COMPLETED', 'wrong', 'W3'),
                                          (b'wpa_state=ASSOCIATING', str(ctrl), 'W4'),
                                          (b'ssid=wpa_state=COMPLETED', str(ctrl), 'W4'),
                                          (b'wpa_state=COMPLETED\n', str(ctrl), None)]:
                time = MagicMock()
                time.monotonic.side_effect = [0, 1, 42]
                self.radio.update(HERE=here, time=time)
                with patch.object(Path, 'is_socket', return_value=True), patch.object(socket, 'socket') as sock:
                    peer = sock.return_value.__enter__.return_value
                    peer.recvfrom.return_value = (state, sender)
                    result = self.radio['authenticated'](proc, ctrl)
                    peer.sendto.assert_called_once_with(b'STATUS', str(ctrl))
                self.assertEqual(result and result[:2], expect)

    def test_cleanup_on_address_exception(self):
        with tempfile.TemporaryDirectory() as folder:
            radio = self.radio
            first, second = MagicMock(), MagicMock()
            first.poll.return_value = second.poll.return_value = None
            radio.update(HERE=Path(folder), authenticated=MagicMock(return_value=None),
                         status=MagicMock(), time=MagicMock(),
                         local_address=MagicMock(side_effect=OSError(5, 'private detail')))
            with patch.object(radio['sp'], 'Popen', side_effect=[first,second]):
                self.assertEqual(radio['connect'](b'6162', b'c'*64), 'W6: Radio error 5.')
            first.terminate.assert_called_once()
            second.terminate.assert_called_once()
            self.assertFalse((Path(folder)/'radio.conf').exists())

    def test_menu(self):
        old = (b'menuentry stub {}\n'*6+
               b"menuentry 'Ubuntu 22.04 Response RAM' --id 'kirin-response' {\n"+
               b"linux /kernel "+b" "*750+fix.FLAGS.encode()+b"\ninitrd /kirin-ubuntu-net.gz /kirin-response.gz\n}\n")
        old = b'#'+b' '*(9912-len(old))+b'\n'+old
        with patch.object(host, 'BASELINE', host.sha256(old).hexdigest()):
            new = host.menu(old)
            self.assertTrue(new.startswith(old))
            self.assertEqual(new.count(b'menuentry '), 8)
            self.assertEqual(new.count(b'/kirin-audio-wifi.gz'), 1)
            with self.assertRaises(ValueError):
                host.menu(new)
        source = trial_host.remote_program('jammy-fix')
        for text in ('reboot', 'kirin-response.gz', '/data/'):
            self.assertNotIn(text, source)
        for text in ('checked_stock(spec)', 'data.startswith(MENU.read_bytes())',
                     "data.count(b'menuentry ')==8", 'check_menu(tmp)', '512*1024*1024',
                     'len(new) < 12288', 'remove_exact(path', "[:before['size']]"):
            self.assertIn(text, source)
