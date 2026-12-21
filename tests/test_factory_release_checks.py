import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from tempfile import TemporaryDirectory

from scripts import factory_client as client, factory_wizard as ui
from scripts import factory_portable, factory_prepare, kirin_packages
from trial import factory_health as health


class ReleaseChecks(unittest.TestCase):
    def test_offline_help_inventory_and_links(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp)
            paths=factory_portable.help_files(folder)
            names=['TROUBLESHOOTING.md','AI-HELP.md','AI-REPORT.txt']
            self.assertEqual([p.name for p in paths],names)
            self.assertEqual(set(folder.iterdir()),set(paths))
            basics,guide,report=[p.read_text(encoding='utf8') for p in paths]
            self.assertIn('(AI-HELP.md)',basics)
            self.assertIn('(AI-REPORT.txt)',guide)
            self.assertIn('AI-HELP.md',report)
            self.assertEqual([line.split()[1] for line in guide.splitlines() if line.startswith('## S')],
                             ['S%02d'%i for i in range(1,16)])
            with patch.object(health,'output',return_value=None), patch.object(Path,'is_file',return_value=True):
                for label,_ in health.checks():
                    if label.split()[0] not in health.VERSIONS:
                        self.assertIn(label,guide)
            with self.assertRaises(FileExistsError):
                factory_portable.help_files(folder)

    def test_installed_health_matches_versions(self):
        self.assertEqual(health.VERSIONS,kirin_packages.VERSIONS)
        src=factory_prepare.worker({})
        ns={'__name__':'test'}
        exec(src,ns)
        self.assertEqual(ns['HEALTH'],kirin_packages.read('factory_health.py'))
        self.assertNotIn(b"'sudo'",ns['HEALTH'])
        self.assertNotIn(b'http',ns['HEALTH'])

    def test_no_false_pass_for_missing_audio_and_clock(self):
        def reply(*args):
            if 'kirin-amp.service' in args:
                return 'inactive'
            if 'ExecMainStartTimestampMonotonic' in args:
                return '0'
            if args[0]=='resolvectl':
                return 'Link 3 (wlan0):'
            if 'Result' in args:
                return 'success'
            if args[0]=='dpkg':
                return None
            return 'active'
        with patch.object(Path,'is_file',return_value=True),patch.object(health,'output',reply):
            results=dict(health.checks())
        for key in ('Speaker amplifier','Clock service ran','DNS configured','Package audit'):
            self.assertFalse(results[key],key)

    def test_stage_requires_inspection(self):
        with TemporaryDirectory() as t,patch.object(client,'local_check'),patch.object(client,'connect') as connect:
            root=Path(t).resolve()
            with self.assertRaisesRegex(ValueError,'inspection changed'):
                client.perform('stage','','',root,root,None,'',Mock(),Mock())
            connect.assert_not_called()

    def test_changed_machine_stops_before_writes(self):
        host=client.host
        record={'stock':{},'binding':'changed','public':'client'}
        with TemporaryDirectory() as t,patch.object(host.prep,'assemble',return_value=({},record)), \
             patch.object(host.inspect_boot,'read_checked',return_value={}), \
             patch.object(host.boot.net,'identity',return_value=(None,b'')), \
             patch.object(host,'differences',return_value=''),patch.object(host,'save_stock') as save:
            root=Path(t).resolve()
            run=Mock(side_effect=[b'{"status":"sample_match_only"}',b'10.0.0.0 1'])
            approval=Mock()
            with self.assertRaisesRegex(ValueError,'inspection changed'):
                host.enroll(run,Mock(return_value=b'{}'),'stage',None,(None,None,None),None,
                            root,root,approval,expected='old')
            approval.assert_not_called()
            save.assert_not_called()

    def test_after_write_failure_no_backdoor_to_stage(self):
        wizard=Mock(busy=False,stopped=True,index=2)
        ui.Wizard.go(wizard)
        wizard.ip.get.assert_not_called()
        self.assertIn('不匹配',ui.message(ValueError('installer source changed')))
        self.assertIn('不要重新分区',ui.message(ValueError('remote operation stopped')))
