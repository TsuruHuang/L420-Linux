"""Tiny artificial files only. Never run the privileged capacity probe here."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from probes import capacity_limits as limits


class CapacityLimitsTests(unittest.TestCase):
    def test_recovery_inventory(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            root = Path(tmp)
            store = root / 'backup'
            store.mkdir()
            (root / 'other').write_bytes(b'abc')
            (store / 'example.md5').write_bytes(b'system opaque')
            (store / 'unnamed').write_bytes(b'hsqs')
            report = limits.recovery(root)
            self.assertEqual(report['regular_files'], 3)
            self.assertEqual(report['backup_files'], 2)
            self.assertEqual(report['backup_bytes'], 17)
            self.assertEqual(report['logical_bytes'], 20)
            self.assertEqual(report['backup_shapes'], [
                [13, '.md5', None, ['system']], [4, 'other', 'squashfs', []]])
            self.assertNotIn('opaque', str(report))

    def test_uos_dry_run(self):
        def fake_read(root, name):
            return {'etc/fstab': '# LABEL=SWAP none swap sw 0 0\nUUID=sample none swap sw,noauto 0 0\n',
                    'etc/deepin/ab-recovery.json': '{}'}.get(name, '')

        stats = SimpleNamespace(returncode=0, stdout=b'Number of files: 17 (reg: 9)\nTotal file size: 24 bytes\n')
        with patch.object(limits, 'small', fake_read), patch.object(limits, 'run', return_value=stats) as run:
            report = limits.uos('source', {'swap': 'sample'}, 'empty')
            run.assert_called_once_with('rsync', '-axnX', '--stats', '--no-human-readable', 'source/', 'empty/')
        self.assertEqual(report['fstab_swaps'], 1)
        self.assertTrue(report['fstab_matches'] and report['noauto'])
        self.assertFalse(report['resume_config_match'])
        self.assertEqual((report['rsync_bytes'], report['rsync_items']), (24, 17))
        self.assertNotIn('sample', str(report))

    def test_estimator_rejects_data_and_swap_before_open(self):
        with patch('builtins.open') as opened:
            for slot in (1, 2, 5, 7, 8):
                with self.assertRaises(RuntimeError):
                    limits.estimate('/dev/sdd' + str(slot), None, 0)
            opened.assert_not_called()
