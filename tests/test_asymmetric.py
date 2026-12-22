"""Synthetic geometry and block accounting only."""
import unittest
from unittest.mock import patch

from lab import asymmetric as sim


class AsymmetricTests(unittest.TestCase):
    def test_fixture(self):
        with patch.multiple(sim.base, SIZES=sim.SIZES, PAIR=sim.DATA+sim.PAIR):
            self.assertEqual(sim.base.geometry(sim.base.headers(),sim.base.SIZE//4096),sim.base.parts())
            self.assertEqual(sim.base.parts()[4][1],sim.TARGET_BLOCKS*8)
            self.assertEqual(sim.base.parts()[7][1],48*1024*2048)
            script = sim.base.phase('pair')
            self.assertIn(sim.base.TAG, script)
            self.assertIn(b'linux,dummy-virt', script)
            self.assertNotIn(b'/dev/sd', script)
            self.assertNotIn(b'FILL_BYTES', script)
            self.assertIn(str(sim.TARGET_BLOCKS).encode(), script)
        self.assertNotEqual(sim.base.SIZES,sim.SIZES)

    def test_projection(self):
        initial = 75290706
        end = 94899820
        for percent, available, expected in [(5,90060876,290.65),(2,92961781,301.71),(1,93928749,305.40)]:
            self.assertEqual(94899813 - sim.TARGET_BLOCKS*percent//100 - 4096, available)
            self.assertEqual(round(sim.project(initial,end,percent),2),expected)
        self.assertAlmostEqual(sim.project(initial,end,1)-sim.project(initial,end,5),14.75476,places=4)
        with self.assertRaises(ValueError):
            sim.project(initial,end,3)
        with self.assertRaises(ValueError):
            sim.project(initial,initial,1)
