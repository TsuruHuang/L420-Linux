import ast
import struct
import unittest
from unittest.mock import MagicMock, patch

from lab import home_check, jammy_login as lab
from trial import jammy_login, jammy_ram_build, jammy_retry_build


class LoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        entry = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                 b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(jammy_ram_build.native, 'core', return_value=(entry, {})):
            cfg = dict(home_check.SPEC, bytes=1234, sha256='0'*64)
            _, files = jammy_retry_build.parts(cfg, b'')
        cls.radio = files['radio.py'][1]
        cls.preview = files['payload/usr/local/bin/wifi'][1]
        cls.app = jammy_login.form(cls.preview)

    def test_form_is_separate(self):
        self.assertIn(b'remember.set_sensitive(False)', self.preview)
        self.assertNotIn(b'kirin_jammy_login', self.preview)
        self.assertNotIn(b'kirin_jammy_ram', self.app)
        self.assertIn(b'box.add(forget)', self.app)
        self.assertIn(b'start(packet,False)', self.app)
        self.assertIn(b'Secret.password_lookup_sync', self.app)

    def test_submission(self):
        # Isolate just the built submit function. Never load the host keyring.
        mod = ast.parse(self.app)
        mod.body = [node for node in mod.body if getattr(node, 'name', '') == 'submit']
        for uid, response, sends, stores in (
                (1000, b'Wi-Fi connected.', 0, 0),
                (0, b'W6', 1, 0),
                (0, b'Wi-Fi connected.', 1, 1)):
            ns = {key: MagicMock() for key in
                  ('Secret', 'GLib', 'finished', 'socket', 'sockpath', 'schema', 'attrs')}
            ns['socket'].timeout = TimeoutError
            peer = ns['socket'].socket.return_value.__enter__.return_value
            peer.getsockopt.return_value = struct.pack('3i', 42, uid, 0)
            peer.makefile.return_value.readline.return_value = response
            exec(compile(mod, 'test-login', 'exec'), ns)
            ns['submit']('test', True)
            self.assertEqual(peer.sendall.call_count, sends)
            self.assertEqual(ns['Secret'].password_store_sync.call_count, stores)

    def test_mock_only(self):
        src = lab.radio(self.radio)
        self.assertIn(b'linux,dummy-virt', src)
        self.assertIn(b'virtio_net', src)
        self.assertIn(b'jammy_persistent_lab', src)
        self.assertIn(b"'-Dnone','-ilo'", src)
        self.assertNotIn(b'-Dnl80211', src)
        self.assertNotIn(b'mock-reconnected', self.radio)

    def test_restricted_network(self):
        for second in (True, False):
            cmd = lab.jammy_persistent.command(second)
            with self.assertRaises(ValueError):
                lab.network(cmd + ['-nic', 'user'])
            with self.assertRaises(ValueError):
                lab.network(cmd + ['-drive', 'file=extra'])
            lab.network(cmd)
            self.assertIn('user,id=lease,restrict=on,ipv6=off', cmd)
            self.assertFalse(any('hostfwd' in str(s) for s in cmd))
