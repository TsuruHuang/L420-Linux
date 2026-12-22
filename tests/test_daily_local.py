import unittest
from unittest.mock import patch, Mock

from trial import daily_local as app


class LocalInstall(unittest.TestCase):
    def test_local_readback_keeps_old_manifest(self):
        from scripts import jammy_daily_tools as tools
        old = {'files': {'codex':'old', 'kcheck':'check'}}
        current = tools.local_manifest(old)['files']
        self.assertEqual(old['files'], {'codex':'old', 'kcheck':'check'})
        self.assertEqual(current['.codex-before-local'], 'old')
        self.assertEqual(current['rg'], current['codex'])
        self.assertEqual(current['kcheck'], 'check')
        self.assertNotEqual(current['kc'], current['codex'])

    def test_no_privilege_for_background(self):
        with patch.object(app, 'trusted'), patch.object(app.os.path, 'lexists', return_value=False), \
                patch.object(app.os, 'isatty', return_value=False), patch.object(app.subprocess, 'run') as run:
            with self.assertRaisesRegex(SystemExit, 'local terminal'):
                app.prepare()
            run.assert_not_called()

    def test_cancelled_copy(self):
        with patch.object(app, 'trusted'), patch.object(app.os.path, 'lexists', return_value=False), \
                patch.object(app.os, 'isatty', return_value=True), patch.object(app, 'verify') as verify, \
                patch.object(app.os, 'statvfs', create=True, return_value=Mock(f_bavail=2**20, f_frsize=4096)), \
                patch.object(app.subprocess, 'run', return_value=Mock(returncode=1)) as run:
            with self.assertRaisesRegex(SystemExit, 'cancelled'):
                app.prepare()
            verify.assert_called_once_with(app.SOURCE)
            self.assertEqual(run.call_args.args[0], ('/usr/bin/sudo', '--', '/usr/bin/cp', '-an',
                                                     '/opt/kirin-codex', '/usr/local/lib/'))

    def test_unsafe_target(self):
        with patch.object(app.Path, 'lstat', return_value=Mock(st_uid=1000, st_mode=0o100755)):
            with self.assertRaisesRegex(SystemExit, 'unsafe'):
                app.trusted(app.LOCAL)

    def test_lab_guest(self):
        from lab import daily_local as lab
        compile(lab.TEST, 'ram-test', 'exec')
        self.assertIn(b'linux,dummy-virt', lab.TEST)
        self.assertNotIn(b'simulated_admin', (lab.ram.home_build.HERE/'daily_local.py').read_bytes())
