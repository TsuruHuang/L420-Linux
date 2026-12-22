from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from lab import home_check, jammy_lease
from scripts import jammy_lease_host as host, trial_host
from trial import jammy_lease_build as build, jammy_lease as worker


class LeaseTests(unittest.TestCase):
    def setUp(self):
        entry = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                 b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(build.previous.previous.previous.original.native,'core',return_value=(entry,{})):
            cfg = dict(home_check.SPEC,bytes=1234,sha256='0'*64)
            self.entry,self.files = build.parts(cfg,b'')
        self.src = self.files['radio.py'][1]

    def test_scope(self):
        self.assertNotIn(b'dhcpcd',self.src)
        self.assertNotIn(b'udhcpc',self.src)
        self.assertIn(b"'-Dnl80211','-iwlan0'",self.src)
        self.assertNotIn(b'mock-reconnected',self.src)
        self.assertNotIn(b'virtio_net',self.entry)
        self.assertIn(b'cp /bin/busybox /newroot/payload/',self.entry)
        self.assertNotIn('shutdown',self.files)
        self.assertEqual(self.files['payload/etc/systemd/system.conf.d/90-kirin-ram.conf'][1],
                         b'[Manager]\nRebootWatchdogSec=0\n')
        marker=self.files['payload/usr/lib/systemd/system-shutdown/kirin-stage'][1]
        self.assertIn(b'echo ',marker)
        self.assertNotIn(b'/sbin/',marker)
        compile(jammy_lease.Guest.radio_fixture(self.src),'isolated','exec')

    def test_private_subnet(self):
        def validate(ip,mask='255.255.255.0',ctrl='10.0.2.2'):
            return worker.validate(ip,mask,ctrl)
        self.assertEqual(validate('10.0.2.15'),'10.0.2.15/24')
        for ip in ('10.0.2.0','10.0.2.2','10.0.2.255','10.0.3.15','10.0.2.15/16','not an IP'):
            with self.assertRaises(ValueError):
                validate(ip)
        for mask in ('0.0.0.0','0.0.0.255','255.0.255.0'):
            with self.assertRaises(ValueError):
                validate('10.0.2.15',mask)
        with self.assertRaises(ValueError):
            validate('203.0.113.5',ctrl='203.0.113.10')

    def test_menu(self):
        old = (b'menuentry stub {}\n'*8+
               b"menuentry 'Ubuntu 22.04 Early WiFi RAM' --id 'kirin-early-wifi' {\n"+
               b"linux /kernel "+b" "*850+build.FLAGS.encode()+b"\ninitrd /kirin-ubuntu-net.gz /kirin-early-wifi.gz\n}\n")
        old = b'#'+b' '*(12734-len(old))+b'\n'+old
        with patch.object(host,'BASELINE',host.sha256(old).hexdigest()):
            new = host.menu(old)
            self.assertTrue(new.startswith(old))
            self.assertEqual(new.count(b'menuentry '),10)
            with self.assertRaises(ValueError):
                host.menu(new)
        source = trial_host.remote_program('jammy-lease')
        self.assertIn("data.count(b'menuentry ')==10",source)
        self.assertIn('len(new) < 14336',source)
        self.assertNotIn('reboot',source)

    def test_failure_retry_and_success(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules,fcntl=MagicMock()):
            ns={'tempdir':temp}
            exec(self.src.replace(b"HERE = Path('/run/kirin-ssh')",b'HERE = Path(tempdir)'),ns)
            client=MagicMock()
            client.poll.return_value=None
            ns.update(client=client,startup=None,command=lambda key:b'PONG' if key==b'PING' else b'OK',
                      status=MagicMock(),local_address=lambda:True)
            for result,expected in [('bad-auth','W4'),('mismatch','W6'),('timeout','W6'),('error','W5'),
                                    ('bound','Wi-Fi connected.')]:
                def authenticate(*args):
                    self.assertFalse(ns['WANT'].exists())
                    return 'W4' if result=='bad-auth' else None
                ns['authenticated']=authenticate
                def tick(_):
                    self.assertTrue(ns['WANT'].is_file())
                    ns['RESULT'].write_text(result)
                with patch.object(ns['time'],'sleep',side_effect=tick):
                    self.assertTrue(ns['connect'](b'4142',b'c'*64).startswith(expected))
                self.assertEqual(ns['WANT'].exists(),result=='bound')
                self.assertEqual(ns['CONFIG'].read_bytes(),ns['EMPTY'])
                ns['RESULT'].unlink(missing_ok=True)

    def test_bound_and_expiry(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'etc/kirin').mkdir(parents=True)
            (root/'etc/kirin/controller').write_text('10.0.2.2')
            env=dict(ip='10.0.2.15',subnet='255.255.255.0',lease='60',interface='wlan0',
                     router='invalid',dns='unused')
            with patch.multiple(worker,ROOT=root,STATE=root,WANT=root/'want',APPLIED=root/'ip',
                                RESULT=root/'result'), patch.object(worker,'address') as action:
                worker.hook('bound',env)
                action.assert_not_called()
                worker.WANT.touch()
                worker.hook('bound',dict(env,ip='10.0.3.15'))
                self.assertEqual(worker.RESULT.read_text(),'mismatch')
                action.assert_not_called()
                with patch.object(worker,'address',side_effect=OSError), self.assertRaises(OSError):
                    worker.hook('bound',env)
                self.assertFalse(worker.APPLIED.exists())
                worker.hook('bound',env)
                action.assert_called_once_with('replace','10.0.2.15/24','valid_lft','60','preferred_lft','60')
                worker.hook('renew',dict(env,lease='120'))
                self.assertEqual(worker.RESULT.read_text(),'bound')
                worker.hook('deconfig',env)
                action.assert_called_with('del','10.0.2.15/24')
                self.assertFalse(worker.APPLIED.exists())
