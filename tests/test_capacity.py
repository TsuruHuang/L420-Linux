"""Synthetic pages and geometry only. No hardware, network or user data."""
import struct
import unittest

from lab import capacity as sim
from probes.capacity import summary


class CapacityTests(unittest.TestCase):
    def test_geometry(self):
        cases = dict(reserve=(), ubuntu64=(8,), rootb16=(5,), pair16=(4,5), combined=(4,5,8,6),
                     swap8=(8,6,7), swap4=(8,6,7))
        self.assertEqual(set(sim.CASES), set(cases))
        for name, sizes in sim.CASES.items():
            self.assertEqual(sim.direction(sizes), cases[name])
            parts = sim.geometry(sim.headers(sizes), sim.split.BLOCKS)
            self.assertEqual(parts, sim.layout(sizes))
            self.assertEqual(parts[:2], sim.layout(sim.START)[:2])
            self.assertEqual(sum(parts[6]), sum(sim.layout(sim.START)[6]))
            if 7 not in cases[name]:
                self.assertEqual(parts[6], sim.layout(sim.START)[6])
            self.assertEqual(sizes[4]-sim.START[4], sum(sim.START[i]-sizes[i] for i in [2,3,5,6,7]))
            for stage in ('seed', 'shrink', 'check'):
                script = sim.phase(sizes, stage)
                self.assertIn(b'linux,dummy-virt', script)
                self.assertIn(b'KIRIN-LAB-GPT-01', script)
                self.assertNotIn(b'/dev/sd', script)
                first = parts[6][0] if stage == 'check' else sim.layout(sim.START)[6][0]
                self.assertIn(f'vda7/start)" = {first}\n'.encode(), script)
                self.assertEqual(b'mkswap ' in script, 7 in cases[name] and stage != 'shrink')
                self.assertNotIn(b'resize2fs /dev/vda7', script)
        with self.assertRaises(ValueError):
            sim.headers((2,2,25,24,222,19,16,96))

    def test_lab_swap(self):
        for mib in (16, 8, 4):
            script = sim.swap_cycle(mib)
            self.assertIn(str(mib*1024-4).encode(), script)
            self.assertIn(b'swapon /dev/vda7\n', script)
            self.assertIn(b'swapoff /dev/vda7\n', script)
        with self.assertRaises(ValueError):
            sim.swap_cycle(1024)

    def test_ext4(self):
        buf = bytearray(4096)
        struct.pack_into('<H', buf, 1080, 0xef53)
        struct.pack_into('<II', buf, 1028, 65536, 3276)
        struct.pack_into('<I', buf, 1048, 2)
        report = summary(5, buf, 256 << 20)
        self.assertEqual(report['reserved'], 3276)
        self.assertEqual(report['block'], 4096)
        self.assertTrue(report['self_consistent_size'])
        for offset in (1080, 1048, 1360, 1364):
            page = buf.copy()
            page[offset] ^= 1
            with self.assertRaises(ValueError):
                summary(5, page, 256 << 20)
        with self.assertRaises(ValueError):
            summary(5, buf, 128 << 20)

    def test_fat(self):
        buf = bytearray(4096)
        buf[82:90] = b'FAT32   '
        buf[510:512] = b'\x55\xaa'
        struct.pack_into('<HBHB', buf, 11, 4096, 1, 32, 2)
        struct.pack_into('<II', buf, 32, 76800, 75)
        self.assertEqual(summary(1, buf, 300 << 20)['clusters'], 76618)
        with self.assertRaises(ValueError):
            summary(1, buf, 100 << 20)
