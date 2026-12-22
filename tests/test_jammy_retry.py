from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from lab import home_check, jammy_retry
from scripts import jammy_retry_host as host, trial_host
from trial import jammy_retry_build as build


class RetryTests(unittest.TestCase):
    def setUp(self):
        entry = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                 b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(build.previous.previous.previous.previous.original.native,'core',return_value=(entry,{})):
            cfg = dict(home_check.SPEC,bytes=1234,sha256='0'*64)
            self.entry,self.files = build.parts(cfg,b'')
            self.assertEqual(self.entry,build.previous.parts(cfg,b'')[0])
        self.src = self.files['radio.py'][1]
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ns=self.ns={'tempdir':tmp.name}
        with patch.dict(sys.modules,fcntl=MagicMock()):
            exec(self.src.replace(b"HERE = Path('/run/kirin-ssh')",b'HERE = Path(tempdir)'),ns)
        self.original = MagicMock()
        self.original.poll.return_value = None
        ns.update(status=MagicMock(),command=MagicMock(return_value=b'PONG'))

    def test_late(self):
        ns=self.ns
        with patch.object(Path,'is_socket',return_value=False) as present, patch.object(
                ns['time'],'sleep'),patch.object(ns['sp'],'Popen',return_value=self.original) as start:
            ns['prepare']()
            ns['status'].assert_called_with('W3')
            present.return_value=True
            self.assertIsNone(ns['ensure_client']())
            self.original.terminate.assert_not_called()
            self.assertEqual(start.call_count,1)
            ns['command'].assert_called_once_with(b'PING')
            self.assertFalse(ns['WANT'].exists())
            self.assertEqual(ns['CONFIG'].read_bytes(),ns['EMPTY'])

    def test_still_busy(self):
        ns=self.ns
        ns['client']=self.original
        self.original.wait.side_effect=subprocess.TimeoutExpired('vendor',4)
        with patch.object(ns['time'],'sleep'),patch.object(ns['sp'],'Popen') as start:
            self.assertIn('No duplicate',ns['connect'](b'41',b'0'*64))
            start.assert_not_called()
            self.assertFalse(ns['WANT'].exists())
            self.assertFalse(ns['CONFIG'].exists())

    def test_fixture(self):
        for guest in (jammy_retry.Guest,jammy_retry.Restart):
            compile(guest.radio_fixture(self.src),'test','exec')
        for key in (b'not-yet',b'original_client',b'-Dnone',b'mock-reconnected',b'if startup:'):
            self.assertNotIn(key,self.src)

    def test_menu_guards(self):
        old = (b'menuentry stub {}\n'*9+
               b"menuentry 'Ubuntu 22.04 LAN Lease RAM' --id 'kirin-lease' {\n"+
               b"linux /kernel "+b" "*850+build.FLAGS.encode()+b"\ninitrd /kirin-ubuntu-net.gz /kirin-lease.gz\n}\n")
        old = b'#'+b' '*(14134-len(old))+b'\n'+old
        with patch.object(host,'BASELINE',host.sha256(old).hexdigest()):
            new = host.menu(old)
            self.assertTrue(new.startswith(old))
            self.assertEqual(new.count(b'menuentry '),11)
            with self.assertRaises(ValueError):
                host.menu(new)
        source=trial_host.remote_program('jammy-retry')
        self.assertIn("data.count(b'menuentry ')==11",source)
        self.assertIn('len(new) < 16384',source)
        self.assertNotIn('reboot',source)
