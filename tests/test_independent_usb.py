from configparser import ConfigParser
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from trial.independent import usb_setup as usb

ROOT = Path(usb.__file__).parent


class USBTests(unittest.TestCase):
    def test_removable_only(self):
        rules = (ROOT / usb.FILES[2].name).read_text()
        self.assertIn('ENV{ID_BUS}!="usb", GOTO="kirin_usb_end"', rules)
        self.assertIn('SUBSYSTEMS=="usb", DRIVERS=="usb-storage|uas", GOTO="kirin_usb_transport"\n'
                      'GOTO="kirin_usb_end"\nLABEL="kirin_usb_transport"', rules)
        self.assertNotIn('SUBSYSTEMS!=', rules)
        self.assertIn('ATTRS{removable}=="1"', rules)
        self.assertIn('ATTR{removable}=="1"', rules)
        self.assertEqual(rules.count('ENV{UDISKS_IGNORE}="0"'), 1)
        self.assertIn('ENV{ID_FS_TYPE}=="vfat|exfat|ntfs", ENV{UDISKS_IGNORE}="0"', rules)
        self.assertNotIn('RUN+=', rules)
        self.assertNotIn('0xef', rules)

    def test_permissions(self):
        cfg = ConfigParser()
        cfg.read(ROOT / usb.FILES[0].name)
        deny, allow = [cfg[s] for s in cfg.sections()]
        self.assertEqual(deny['Action'], 'org.freedesktop.udisks2.*')
        self.assertEqual(deny['ResultActive'], 'no')
        self.assertEqual(allow['Identity'], 'unix-user:ubuntu')
        self.assertEqual(allow['ResultActive'], 'yes')
        self.assertEqual(allow['ResultInactive'], 'no')
        self.assertEqual(allow['ResultAny'], 'no')
        self.assertEqual(set(allow['Action'].split(';')), {'org.freedesktop.udisks2.' + a for a in
                         ('filesystem-mount', 'eject-media', 'power-off-drive')})
        cfg.read(ROOT / usb.FILES[1].name)
        self.assertEqual(cfg['defaults']['defaults'], 'noexec')
        self.assertNotIn('exec', cfg['defaults']['allow'].split(','))

    def test_require_explicit_denial(self):
        with patch.object(usb, 'output', return_value='123'), patch.object(usb.subprocess, 'run') as cmd:
            for status in (0, 2, 126, 127):
                cmd.return_value.returncode = status
                with self.assertRaisesRegex(RuntimeError, 'filesystem-mount-system'):
                    usb.permissions()

    def test_staging_failure_keeps_mask_and_removes_only_new_files(self):
        with TemporaryDirectory() as tmp:
            paths = tuple(Path(tmp) / p.name for p in usb.FILES)
            files = {p.name: (ROOT / p.name).read_text() for p in paths}
            with patch.object(usb, 'FILES', paths), patch.object(usb, 'guard'), \
                    patch.object(usb, 'output') as cmd, patch.object(usb.os, 'chdir'), \
                    patch.object(usb.os, 'environ', {}), patch.object(usb.time, 'sleep'), \
                    patch.object(usb, 'permissions', side_effect=RuntimeError('policy')):
                with self.assertRaisesRegex(RuntimeError, 'policy'):
                    usb.install(files)
                cmd.assert_called_once_with('udevadm', 'control', '--reload-rules')
                self.assertFalse(any(p.exists() for p in paths))
                paths[0].write_text('existing')
                with self.assertRaisesRegex(RuntimeError, 'pre-existing'):
                    usb.install(files)
                self.assertEqual(paths[0].read_text(), 'existing')
