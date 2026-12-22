"""Exercise the developer workflow without installing, contacting a host or using a device."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile
import zstandard

from scripts import archive_zstd, developer_kit as kit, factory_release as release
from tests.fixtures import scratch


class DeveloperWorkflow(unittest.TestCase):
    def test_clean_export_does_not_depend_on_local_inputs(self):
        with scratch(kit.ROOT / 'references') as tmp:
            exported = Path(tmp) / 'repo'
            files = set(release.sources(exported))
            self.assertEqual((exported / 'MEDIA.json').read_bytes(),
                             (kit.ROOT / 'MEDIA.json').read_bytes())
            self.assertEqual(len(json.loads((exported / 'MEDIA.json').read_bytes())), 7)
            self.assertIn('trial/independent/share_control.py', files)
            self.assertIn('scripts/factory_wizard.py', files)
            self.assertNotIn('scripts/return_seven.py', files)
            self.assertNotIn('scripts/developer_kit.py', files)
            self.assertFalse(any(f.startswith(('references/', 'logs/')) for f in files))
            with self.assertRaises(ValueError):
                release.sources(exported)

    def test_reject_existing_output_and_escape(self):
        with TemporaryDirectory() as temp, patch.object(kit, 'ROOT', Path(temp)):
            folder = kit.destination('dev-1')
            folder.mkdir(parents=True)
            for name in ('dev-1', '', '..', '../outside', 'test/more', 'C:root', 'COM1'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    kit.destination(name)

    def exercise_archive(self, files, expected):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'input.zip'
            inputs = root / 'inputs'
            inputs.mkdir()
            with zipfile.ZipFile(path, 'x') as z:
                z.writestr('ignored.exe', b'never execute downloaded programs')
                z.writestr('../other', b'never extract arbitrary members')
                for name, payload in files:
                    z.writestr(release.product.NAME + '/media/' + name, payload)
            spec = {'example.deb': (3, hashlib.sha256(b'abc').hexdigest())}
            if not expected:
                with self.assertRaises(ValueError):
                    kit.read_kit(path, inputs, spec)
            else:
                kit.read_kit(path, inputs, spec)
                self.assertEqual([f.name for f in inputs.iterdir()], ['example.deb'])
                self.assertEqual((inputs / 'example.deb').read_bytes(), b'abc')
            self.assertFalse((root / 'other').exists())

    def test_read_only_expected_members(self):
        self.exercise_archive([('example.deb', b'abc')], True)

    def test_reject_wrong_missing_and_extra_members(self):
        for files in ([], [('example.deb', b'abd')], [('example.deb', b'longer')],
                      [('example.deb', b'abc'), ('../bad', b'x')]):
            with self.subTest(files=files):
                self.exercise_archive(files, False)

    def test_zstd_frame_without_size(self):
        payload = b'known content' * 2000
        frame = zstandard.ZstdCompressor(write_content_size=False).compress(payload)
        self.assertEqual(archive_zstd.decompress(frame), payload)
