import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import home_check
from scripts import jammy_response_host as plan, trial_host
from trial import jammy_check_build as check, jammy_stats as stats


class ResponseTests(unittest.TestCase):
    def test_no_media_replacement_or_restart(self):
        old = (b'menuentry stub {}\n'*5+
               b"menuentry 'Ubuntu 22.04 Desktop RAM' --id 'kirin-jammy-ram' {\n"+
               b"linux /kernel "+b" "*750+check.FLAGS.encode()+b"\ninitrd /kirin-ubuntu-net.gz /kirin-jammy-ram.gz\n}\n")
        old = b'#'+b' '*(8507-len(old))+b'\n'+old
        with patch.object(plan, 'BASELINE', plan.sha256(old).hexdigest()):
            new = plan.menu(old)
            self.assertTrue(new.startswith(old))
            self.assertEqual(new.count(b'menuentry '), 7)
            self.assertEqual(new.count(b'/kirin-response.gz'), 1)
            with self.assertRaises(ValueError):
                plan.menu(new)
        source = trial_host.remote_program('jammy-response')
        for text in ('reboot', 'kirin-jammy-ram.gz', '/data/'):
            self.assertNotIn(text, source)
        for text in ('checked_stock(spec)', 'data.startswith(MENU.read_bytes())',
                     "data.count(b'menuentry ')==7", 'check_menu(tmp)', '512*1024*1024',
                     'len(new) < 10240', 'remove_exact(path', "[:before['size']]"):
            self.assertIn(text, source)

    def test_isolated_overlay(self):
        cfg = dict(home_check.SPEC, bytes=1234, sha256='0'*64)
        entry = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                 b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(check.original.native, 'core', return_value=(entry, {})):
            base, old = check.original.parts(cfg, b'')
            added, new = check.parts(cfg, b'')
            self.assertNotEqual(check.signature(cfg,b''), check.original.signature(cfg,b''))
        self.assertEqual(base, added)
        for path in ('radio.py', 'layout.py', 'etc/kirin/preview.json',
                     'payload/etc/X11/xorg.conf.d/20-l420.conf'):
            self.assertEqual(new[path], old[path])
        data = new['usr/local/sbin/kirin-system'][1]
        self.assertTrue(new['shutdown'][1].endswith(data))
        for unit in check.MASKS.split():
            self.assertIn(unit.encode(), data)
            self.assertNotIn(unit.encode(), old['usr/local/sbin/kirin-system'][1])
        self.assertEqual(data.split(b'def configure()')[0],
                         old['usr/local/sbin/kirin-system'][1].split(b'def configure()')[0])
        app = new['payload/usr/local/bin/wifi'][1]
        self.assertNotIn(b'/sys/class/net', app)
        self.assertIn(b'remember.set_sensitive(False)', app)
        for name, (_, body) in new.items():
            self.assertNotIn(b'lab-check', body)
            self.assertNotIn(b'kirin-terminal', body)
            self.assertNotIn(b'kc-result', body)
            if 'stats.py' in name:
                for forbidden in (b'subprocess',b'socket',b'/dev/',b'/sys/',b'journalctl'):
                    self.assertNotIn(forbidden,body)

    def test_sample_privacy_and_cpu(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            (proc/'meminfo').write_text('MemAvailable: 4096 kB\nAnonPages: 2048 kB\nShmem: 1024 kB\n')
            (proc/'vmstat').write_text('oom_kill 2\n')
            task = proc/'42'
            task.mkdir()
            (task/'wchan').write_text('access_verify')

            def sample(user, cpu, start=10):
                (proc/'stat').write_text(f'cpu  {cpu} 0 0 {cpu*2} {cpu} 0 0 0 99 0\n')
                (task/'stat').write_text('42 (secret ) title) D '+'0 '*10+f'{user} 0 '+'0 '*6+str(start)+' 0 768')
                return stats.sample(proc)

            first = sample(0,100)
            summary = stats.memory(first, 4096)
            self.assertIn('AnonPages 2 Shmem 1', summary)
            self.assertIn('OOM 2  RSS other 3', summary)
            self.assertNotIn('secret', summary)
            out = stats.report(first, sample(15,120))
            self.assertIn('CPU 25%  IO 25%  available 4 MiB  D 1', out)
            self.assertIn('other 18.8%', out)
            self.assertIn('other/access_verify', out)
            self.assertNotIn('secret', out)
            self.assertNotIn('other 18.8%', stats.report(first, sample(15,120,20)))
