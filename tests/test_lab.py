"""Offline tests. No guest is launched and no real disk is opened."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zlib import crc32

from lab import build, vm, run
from scripts.boot_archive import members


class LabChecks(unittest.TestCase):
    def test_gpt_crc_backup_table_and_resume_marker(self):
        with tempfile.TemporaryDirectory() as d:
            for extended in (False, True):
                disk = Path(d, "dedicated.raw" if extended else "lab.raw")
                vm.create_disk(disk, extended)
                end = disk.stat().st_size // 512 - 1
                with disk.open('rb') as f:
                    for sector, other in ((1, end), (end, 1)):
                        f.seek(sector*512)
                        header = bytearray(f.read(92))
                        self.assertEqual(header[:8], b"EFI PART")
                        self.assertEqual(struct.unpack_from('<QQ', header, 24), (sector, other))
                        expected, = struct.unpack_from('<I', header, 16)
                        header[16:20] = bytes(4)
                        self.assertEqual(crc32(header), expected)
                        location, count, size, digest = struct.unpack_from('<QIII', header, 72)
                        f.seek(location*512)
                        table = f.read(count*size)
                        self.assertEqual(crc32(table), digest)
                        for i, start in [(5, vm.DATA_START), (7, vm.SWAP_START), (8, vm.UBUNTU_START)]:
                            first, = struct.unpack_from('<Q', table, (i-1)*size + 32)
                            self.assertEqual(first * 512, 0 if i == 8 and not extended else start)
                    f.seek(vm.SWAP_START + 4096 - 10)
                    self.assertEqual(f.read(10), b'S1SUSPEND\0')
                with self.assertRaises(FileExistsError):
                    vm.create_disk(disk)

    def test_no_unmarked_files_and_no_device_passthrough(self):
        with tempfile.TemporaryDirectory() as d, patch.object(vm, "CACHE", Path(d)), \
             patch.object(vm.subprocess, "run") as launch:
            folder = Path(d) / 'run'
            folder.mkdir()
            bad = folder / "bad.raw"
            with bad.open('wb') as f:
                f.truncate(vm.SIZE)
            with self.assertRaisesRegex(ValueError, 'marker'):
                vm.vm(folder, bad, "boot", "boot")
            with self.assertRaises(ValueError):
                vm.vm(folder, bad, "boot", "../../bad")
            launch.assert_not_called()
            disk = folder / "disk.raw"
            vm.create_disk(disk)

            def mock_qemu(args, **kwargs):
                self.assertEqual(args[args.index("-nic")+1], "none")
                self.assertEqual(args[args.index("-monitor")+1], "none")
                self.assertIn("-nodefaults", args)
                self.assertEqual(args.count("-drive"), 1)
                self.assertEqual(args[args.index("-drive")+1],
                                 "file=disk.raw,if=none,id=lab,format=raw,readonly=on")
                self.assertIn("noresume", args[args.index("-append")+1].split())
                kwargs['stdout'].write(b"LAB result=mock\n")
                return subprocess.CompletedProcess(args, 0)
            launch.side_effect = mock_qemu
            self.assertEqual(vm.vm(folder, disk, "boot", "positive")['result'], 'mock')

    def test_traffic_boundary_and_positive_controls(self):
        with tempfile.TemporaryDirectory() as d:
            trace = Path(d) / 'events'
            first = vm.SWAP_START // vm.SECTOR - 3
            trace.write_text(f"virtio_blk_handle_read vdev 42 req 84 sector {first} nsectors 5\n")
            counts = run.traffic(trace)
            self.assertEqual(counts['swap_read'], 2)
            self.assertNotIn('ubuntu_read', counts)
            run.validate_io('observe', counts)
            with self.assertRaises(ValueError):
                run.validate_io('missing', counts)
            trace.write_text("virtio_blk_handle_read vdev 42 req 84 sector 0 nsectors 8\n"
                             "virtio_blk_handle_write vdev 42 req 84 sector 100 nsectors 8\n")
            with self.assertRaises(ValueError):
                run.validate_io('persistent', run.traffic(trace, dedicated=True))
            trace.write_text(f"virtio_blk_handle_read vdev 42 req 84 sector {vm.SIZE//512-40} nsectors 40\n")
            self.assertNotIn('ubuntu_read', run.traffic(trace))
            for bad in ('', 'truncated event'):
                trace.write_text(bad)
                with self.assertRaises(ValueError):
                    run.traffic(trace)

    def test_cpio_layout(self):
        archive = build.Cpio()
        archive.add('init', b'hello')
        archive.link('shell', 'init')
        archive.add('TRAILER!!!', mode=0)
        entries = members(archive.raw)[1]
        self.assertEqual(entries['init'][1], b'hello')
        self.assertEqual(entries['shell'][1], b'init')

    def test_phase2_evidence(self):
        evidence = build.LAB.parent / 'evidence'
        result = json.loads((evidence / "phase2.json").read_text(encoding="utf8"))
        self.assertEqual(result['inputs_sha256'], vm.disk_hash(evidence / 'phase2-inputs.json'))
        self.assertEqual(result['passed'], len(run.RESULTS))
        self.assertEqual(set(run.RESULTS), {entry['case'] for entry in result['cases']})
        for entry in result['cases']:
            with self.subTest(case=entry['case']):
                changed = [k for k in entry['before'] if k != 'whole' and entry['before'][k] != entry['after'][k]]
                self.assertEqual(changed, entry['changed'])
                self.assertEqual(bool(changed), entry['before']['whole'] != entry['after']['whole'])
                run.validate(entry['case'], entry['guest'], changed)
                run.validate_io(entry['case'], entry['sectors'])
