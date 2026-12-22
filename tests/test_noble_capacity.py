import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from probes import noble_capacity as probe


class CapacityProbe(unittest.TestCase):
    def test_group_map_independent_of_stale_summary(self):
        text = (b'Header\nGroup descriptor size: 64\nGroup 0: (Blocks 0-7)\n'
                b'  3 free blocks, 4 free inodes\n  Free blocks: 2-3, 5\n'
                b'Group 1: (Blocks 8-15)\n  1 free block, 1 free inode\n  Free blocks: 15\n')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(probe.occupied(text,dict(blocks=16,free=9)),[(0,2),(4,5),(6,8),(8,15)])
            for bad in (text.replace(b'2-3, 5',b'2-3, 3'),text.replace(b'2-3, 5',b'2-3, 9'),
                        text.replace(b'3 free blocks',b'5 free blocks'),text.split(b'Group 1')[0]):
                with self.assertRaises(ValueError):
                    probe.occupied(bad,dict(blocks=16,free=4))

    def test_readonly_checker_may_exit_zero_with_wrong_totals(self):
        with patch.object(probe,'cmd',return_value=b'Pass 5\nFree blocks count wrong\nFix? no\n'):
            with self.assertRaisesRegex(ValueError,'copy fsck'):
                probe.verify(Path('fixture'))

    def test_writes_require_private_trial(self):
        for file in ('home.img','system.img','trial'):
            with self.assertRaisesRegex(ValueError,'RAM only'):
                probe.ram_only(Path('fixture'),Path('fixture')/file)

    def test_refuse_non_enrolled_action(self):
        with contextlib.redirect_stdout(io.StringIO()), patch.object(probe.os,'umask'), \
                patch.object(probe.os,'environ',{}), patch.object(probe,'cmd') as cmd:
            with self.assertRaises(SystemExit):
                probe.main('other','missing','min')
            with self.assertRaises(SystemExit):
                probe.main('home','missing','/dev/sdd5')
            cmd.assert_not_called()
