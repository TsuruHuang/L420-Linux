import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab import oem_compat, factory_jammy
from probes import factory_readiness as probe
from scripts import partition_plan
from trial.home_build import PARTS


class FactoryTests(unittest.TestCase):
    def setUp(self):
        # Minimal fake sysfs, no device files or symlinks.
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        self.disk = Path(tmp.name)/'sdb'
        (self.disk/'queue').mkdir(parents=True)
        (self.disk/'size').write_text(str(510740398080//512))
        (self.disk/'removable').write_text('0')
        for key in ('logical_block_size', 'physical_block_size'):
            (self.disk/'queue'/key).write_text('4096')
        for i, (start, length) in enumerate(PARTS, 1):
            node = self.disk/('sdb'+str(i))
            node.mkdir()
            for key, value in dict(partition=i, dev='8:'+str(i), start=start, size=length).items():
                (node/key).write_text(str(value))
        self.mounts = {path: [('8:'+str(i), '/', kind)] for i, (path, kind) in probe.MOUNTS.items()}

    def match(self, slot=3):
        return probe.matches_disk(self.disk/('sdb'+str(slot)), self.mounts)

    def test_factory_geometry_independent_of_disk_letter(self):
        self.assertEqual(probe.reference(), PARTS)
        self.assertTrue(self.match())
        self.assertFalse(self.match(4))

    def test_direct_48_gib_split_protects_oem_partitions(self):
        old = probe.reference()
        with patch.object(oem_compat, 'parts', return_value=old):
            table = oem_compat.headers()
        new = partition_plan.plan(table, oem_compat.SIZE//4096, old, factory_jammy.SIZE)
        self.assertEqual(old[:4]+old[5:], new[:4]+new[5:7])
        self.assertEqual(new[4], [old[4][0], 349051*2048])
        self.assertEqual(new[7], [sum(new[4]), 49152*2048])
        self.assertEqual(sum(new[7]), old[5][0])

    def test_unmarked_disk_never_runs_a_vm(self):
        with patch.object(factory_jammy.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                factory_jammy.boot(self.disk/'blank.raw', Path('media'))
            run.assert_not_called()

    def test_already_installed(self):
        (self.disk/'sdb8').mkdir()
        (self.disk/'sdb8/partition').write_text('8')
        self.assertFalse(self.match())

    def test_migrated_machine_requires_contiguous_data_and_warning(self):
        from scripts import migration_plan
        current = migration_plan.layout(migration_plan.FULL)
        for reclaim in (False, True):
            with self.subTest(reclaim_into_data=reclaim):
                for i, (start, length) in enumerate(current[:7], 1):
                    if i == 5 and reclaim:
                        self.assertEqual(start + length, current[7][0])
                        length += current[7][1]
                    node = self.disk/('sdb'+str(i))
                    (node/'start').write_text(str(start))
                    (node/'size').write_text(str(length))
                self.assertEqual(self.match(),reclaim)
                if reclaim:
                    from scripts.factory_install import differences
                    parts = current[:7]
                    parts[4] = [parts[4][0],parts[4][1]+current[7][1]]
                    self.assertIn('Data',differences(dict(known_model=True,size=510740398080,parts=parts)))

    def test_bad_sector_or_extent(self):
        for key in ('queue/physical_block_size', 'queue/logical_block_size', 'sdb5/start', 'sdb7/size'):
            file = self.disk/key
            old = file.read_text()
            file.write_text('512')
            self.assertFalse(self.match(), key)
            file.write_text(old)

    def test_mount_roles_and_ambiguity(self):
        self.mounts['/extra'] = [('8:4', '/', 'ext4')]
        self.assertFalse(self.match())
        del self.mounts['/extra']
        self.mounts['/data'] *= 2
        self.assertFalse(self.match())
        self.mounts['/data'] = [('8:5', '/other', 'ext4')]
        self.assertFalse(self.match())

    def test_unknown_never_reports_match_or_error_contents(self):
        with patch.object(probe, 'layout', side_effect=PermissionError('private')), \
                patch.object(probe, 'Path', side_effect=lambda path: self.disk/Path(path).name):
            report = probe.report()
        self.assertEqual(report['checks']['seven_partitions_and_mounts'], 'unknown')
        self.assertEqual(report['status'], 'stop')
        self.assertNotIn('private', json.dumps(report))
        self.assertFalse(report['write_allowed'])

    def test_full_match_still_has_no_write_stage(self):
        dmi = self.disk/'id'
        dmi.mkdir()
        (dmi/'product_name').write_text('HUAWEI QingYun L420 KLVV-W5821D')
        (dmi/'board_name').write_text('SP1KVVM')
        (dmi/'board_version').write_text('L1018')
        (dmi/'bios_version').write_text('1.00.71')
        (self.disk/'efi').mkdir()
        (self.disk/'meminfo').write_text('MemTotal:       16212320 kB\n')
        (self.disk/'os-release').write_bytes(b'fixture')
        fake = SimpleNamespace(machine='aarch64', release='5.4.96-arm64-desktop')
        with patch.object(probe, 'Path', side_effect=lambda path: self.disk/Path(path).name), \
                patch.object(probe, 'RELEASE', probe.hashlib.sha256(b'fixture').hexdigest()), \
                patch.object(probe, 'layout', return_value=True), \
                patch.object(probe.os, 'uname', return_value=fake, create=True), \
                patch.object(probe.os, 'sysconf', return_value=4096, create=True):
            self.assertEqual(probe.report()['status'], 'sample_match_only')
            self.assertFalse(probe.report()['write_allowed'])
            (dmi/'board_name').write_text('other')
            self.assertEqual(probe.report()['status'], 'stop')
