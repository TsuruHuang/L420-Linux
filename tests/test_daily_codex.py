import io
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import daily_codex as host
from trial import daily_kc as kc


class DailyCli(unittest.TestCase):
    def test_user_launcher(self):
        src=host.launcher()
        self.assertNotIn(b'sudo',src)
        self.assertNotIn(b'os.system(',src)
        self.assertNotIn(b'socket.',src)
        self.assertNotIn(b'/etc/systemd',src)
        self.assertFalse(set(kc.env(kc.HOME)) & {'SSH_AUTH_SOCK','OPENAI_API_KEY','LD_PRELOAD','PYTHONPATH'})
        self.assertTrue(kc.env(kc.HOME)['PATH'].replace('\\','/').startswith('/home/ubuntu/bin/kirin-tools-v1/bin:'))
        with patch.object(kc.os,'getuid',return_value=0,create=True), \
                patch.object(kc.os,'geteuid',return_value=0,create=True),self.assertRaises(SystemExit):
            kc.main([])

    def test_fault_categories(self):
        with patch.object(Path,'read_text',return_value='access_verify\n'):
            with patch.object(os,'read',side_effect=BlockingIOError):
                self.assertEqual(kc.phase(100,7),'exec-verify')
            with patch.object(os,'read',return_value=b''):
                self.assertEqual(kc.phase(100,7),'app-verify')

    def test_second_choice_and_bound(self):
        with patch.object(kc.tempfile,'TemporaryDirectory') as temp,patch.object(Path,'mkdir'), \
                patch.object(kc,'memory_copy',return_value=Path('/run/user/1000/test/codex')), \
                patch.object(kc,'trial',side_effect=['ok','exec-verify','ok','ok','ok']) as trial, \
                patch('sys.stdout',io.StringIO()) as out:
            temp.return_value.__enter__.return_value='/no-disk'
            self.assertEqual(kc.check(),0)
            self.assertIn('home=exec-verify ram=ok help=ok sandbox=ok',out.getvalue())
            self.assertEqual(trial.call_count,5)
            self.assertTrue(all(call.args[-1]<=45 for call in trial.call_args_list))

    def test_publication_guard(self):
        self.assertIn("os.link(str(stage),str(dest)",host.ADD)
        self.assertNotIn('replace(',host.ADD)
        self.assertNotIn('reboot',host.ADD)
        self.assertNotIn("'-w'",host.COMPARE)
        self.assertIn("private/'.kc-stage'",host.ADD)
        with patch.object(host.tools,'run') as verify, self.assertRaises(ValueError):
            host.publish(None,None,None,'untested')
        verify.assert_not_called()

    def test_lab_exit_after_checks(self):
        from lab.daily_kc import Guest,daily
        text=Guest.login_script((daily.build.LAB/'jammy_l420.sh').read_bytes().replace(b'\r\n',b'\n'))
        self.assertEqual(text.count(b'trap - EXIT'),1)
        self.assertLess(text.index(b'ram sandbox'),text.index(b'trap - EXIT'))
        self.assertLess(text.index(b'trap - EXIT'),text.index(b'echo JAMMY-EXIT'))
        self.assertNotIn(b'jammy_l420_lab',host.launcher())
