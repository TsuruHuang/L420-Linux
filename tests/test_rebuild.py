"""The rebuild must be runnable without any history, hardware or release media."""
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from lab import factory_jammy, jammy_apt, jammy_export
from scripts import rebuild as host, rebuild_project as worker
from tests.fixtures import scratch


class Rebuild(unittest.TestCase):
    def test_input_lock_covers_only_raw_inputs(self):
        specs = host.records()
        urls = host.mirrors()
        self.assertEqual(len(specs), 1216)
        self.assertEqual(len([n for n in specs if n.startswith(host.WHEELS)]), 22)
        self.assertEqual(len([n for n in specs if n.startswith(host.DEBS)]), 1145)
        self.assertEqual(sum(n for n, _ in specs.values()), 1733969168)
        self.assertEqual(set(specs)-set(urls), {host.KEYRING})
        self.assertTrue(all(link.startswith('https://') for links in urls.values() for link in links))
        for name in specs:
            self.assertNotIn(Path(name).name, {'jammy.squashfs', 'kirin-ubuntu-ram.gz'})
            self.assertFalse(name.endswith(('.raw', '.log', '.cpio', '.kernel', '.zip')))
        self.assertEqual(specs['p2/7zip.exe'][1], host.evidence('phase2-inputs')['7zip_sha256'])
        self.assertEqual(specs['p3/ubuntu-24.04-minimal-cloudimg-arm64-root.tar.xz'][1], worker.trial.SHA)

    def test_early_steps_do_not_fetch_the_desktop(self):
        specs = host.records()
        dev = host.subset(specs, 'test')
        lab = host.subset(specs, 'lab')
        ram = host.subset(specs, 'ram')
        self.assertEqual(len(dev), 22)
        self.assertTrue(set(dev) < set(lab) < set(ram) < set(specs))
        self.assertIn('p2/qemu.exe', lab)
        self.assertIn(host.KEYRING, ram)
        self.assertFalse(any(n.startswith('jammy/') for n in ram))

    def test_explicit_local_cache_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(host, 'response') as network:
            folder = Path(tmp).resolve()
            ref = folder/'new'
            specs = {'source': [3, sha256(b'abc').hexdigest()]}
            old = folder/'source'
            old.write_bytes(b'abc')
            with patch.object(host, 'REF', ref):
                host.stage(specs, folder, fetch=True)
                host.stage(specs, fetch=True)
                self.assertEqual((ref/'source').read_bytes(), b'abc')
                (ref/'source').write_bytes(b'xyz')
                with self.assertRaises(ValueError):
                    host.stage(specs, folder, fetch=True)
                self.assertEqual(old.read_bytes(), b'abc')
                self.assertEqual((ref/'source').read_bytes(), b'xyz')
            network.assert_not_called()

    def test_no_implicit_download(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(host, 'response') as network:
            ref = Path(tmp).resolve()
            with patch.object(host, 'REF', ref):
                with self.assertRaisesRegex(ValueError, 'missing inputs'):
                    host.stage({'missing': [1, '0'*64]})
            network.assert_not_called()

    def test_reject_extra_archive_members_and_changed_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp).resolve()
            ref = parent/'new'
            specs = {'input': [3, sha256(b'abc').hexdigest()]}
            archive = parent/'fake.zip'
            with patch.object(host, 'REF', ref):
                for entries in [{'input': b'abc', '../unsafe': b'bad'}, {'input': b'xyz'}]:
                    with zipfile.ZipFile(archive, 'w') as z:
                        for k, v in entries.items():
                            z.writestr(k, v)
                    with self.assertRaises(ValueError):
                        host.stage(specs, bundle=archive)
                self.assertFalse((parent/'unsafe').exists())
                self.assertFalse((ref/'input').exists())

    def test_input_zip_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            data = b'clean'
            specs = {'a': [len(data), sha256(data).hexdigest()]}
            (root/'a').write_bytes(data)
            (root/'private').write_bytes(b'do not archive')
            with patch.object(host, 'REF', root):
                host.save_inputs(specs)
                with self.assertRaises(FileExistsError):
                    host.save_inputs(specs)
            with patch.object(host, 'REF', root/'unpacked'):
                host.stage(specs, bundle=root/host.ARCHIVE)
                self.assertEqual((host.REF/'a').read_bytes(), data)
                self.assertFalse((host.REF/'private').exists())

    def test_fetch_only_missing_file_and_check_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp).resolve()
            specs = {k: [3, sha256(b'abc').hexdigest()] for k in ('present', 'new')}
            (ref/'present').write_bytes(b'abc')
            with patch.object(host, 'REF', ref), patch.object(host, 'mirrors', return_value={
                    'new': ['https://example.invalid/1', 'https://example.invalid/2']}), \
                    patch.object(host, 'response', side_effect=[io.BytesIO(b'bad'), io.BytesIO(b'abc')]) as get:
                host.stage(specs, fetch=True)
                self.assertEqual((ref/'new').read_bytes(), b'abc')
                self.assertEqual(get.call_count, 2)
            with self.assertRaises(ValueError):
                host.response('http://example.invalid')

    def test_path_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('../escaped', 'x/../y', 'c:escape', 'test:stream', 'a\\b'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    host.path_in(Path(tmp).resolve(), name)
            with patch.object(jammy_export.noble_check, 'verified_assets'):
                with self.assertRaises(ValueError):
                    jammy_export.export_disk(Path(tmp).resolve()/'target.raw')

    def test_installer_uses_offline_inputs(self):
        cmd = jammy_apt.command(False)
        self.assertEqual(cmd[cmd.index('-nic')+1], 'none')
        drives = [cmd[i+1] for i, arg in enumerate(cmd) if arg == '-drive']
        self.assertEqual(len(drives), 3)
        self.assertIn('target.raw', drives[0])
        self.assertTrue(all('readonly=on' in d for d in drives[1:]))
        self.assertNotIn('-virtfs', cmd)

    def test_guest_must_finish_all_checks(self):
        audit = host.evidence('jammy-apt')
        lines = ['JAMMY-'+s for s in ('UNPACK', 'INSTALL', 'AUDIT-OK', 'INSTALLED', 'BUILD-CLEAN')]
        lines += [k+'\t'+v for k, v in audit['versions'].items()]
        lines += [str(audit['installed_before_tree'])]
        valid = '\r\n'.join(lines)
        worker.audit_install(valid, audit)
        for invalid in (valid+' LAB-FAILED', valid.replace('1726', '5'),
                        valid.replace('JAMMY-BUILD-CLEAN', ''), valid.replace('ubuntu-desktop', 'dummy')):
            with self.assertRaises(ValueError):
                worker.audit_install(invalid, audit)

    def test_local_media_is_scoped_to_a_new_export(self):
        original = (host.ROOT/'MEDIA.json').read_bytes()
        spec = (1 << 30, 'e'*64)
        with scratch(host.REF) as tmp:
            repo = Path(tmp)/'export'
            version, inventory = worker.export_profile(repo, spec)
            self.assertIn('+local.', version)
            self.assertEqual(json.loads((repo/'MEDIA.json').read_bytes())['jammy.squashfs'], list(spec))
            self.assertEqual(inventory['jammy.squashfs'], spec)
            self.assertIn(spec[1], (repo/'scripts/factory_kit.py').read_text('utf8'))
            self.assertIn(version, (repo/'scripts/factory_version.py').read_text('utf8'))
            self.assertFalse((repo/'scripts/rebuild.py').exists())
            self.assertFalse((repo/'trial/bootstrap').exists())
        self.assertEqual((host.ROOT/'MEDIA.json').read_bytes(), original)
        self.assertEqual(worker.factory_media.inventory()['jammy.squashfs'], factory_jammy.ORIGINAL)
