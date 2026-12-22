import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
import uuid

from trial.independent import shared as share
from scripts import independent_shared as host


class ShareProtection(unittest.TestCase):
    def test_payload_is_independent_only(self):
        for apply in (False, True):
            script = host.payload({}, apply)
            self.assertTrue(script.endswith(str(apply).encode()+b')\n'))
            self.assertIn(b"independent(cfg)", script)
            self.assertIn(b'Restart=no', script)
            self.assertIn(b'ConditionKernelCommandLine=kirin_partition', script)
            self.assertIn(b'TimeoutStopSec=90', script)
            self.assertIn(b"create=True, preview=True", script)
            self.assertLess(script.index(b'if not apply:'), script.index(b'finish_file(path, payload'))
            for unsafe in (b'mkfs', b'sfdisk', b'losetup', b'--lazy', b'--force', b'--recursive',
                           b'/dev/vda', b'poweroff', b'reboot'):
                self.assertNotIn(unsafe, script)
        for name in ('../backup-invalid', 'backup-a/b', 'elsewhere', 'backup-a..b'):
            with self.assertRaises(ValueError):
                host.enrollment(name)

    def test_only_clean_enrolled_data(self):
        name = uuid.uuid4()
        sb = bytearray(1024)
        sb[56:60] = b'\x53\xef\x01\x00'
        sb[104:120] = name.bytes
        struct.pack_into('<I', sb, 4, 73728)
        struct.pack_into('<I', sb, 24, 2)
        share.filesystem(sb, str(name), 288 << 20)
        for offset in (4, 24, 56, 58, 96, 104, 232, 336, 404):
            with self.subTest(offset=offset), self.assertRaises(RuntimeError):
                altered = sb.copy()
                altered[offset] ^= 4
                share.filesystem(altered, str(name), 288 << 20)

    def test_no_resume_or_shared_swap(self):
        name = uuid.uuid4()
        swap = bytearray(4096)
        swap[-10:] = b'SWAPSPACE2'
        swap[1036:1052] = name.bytes
        flags = ['kirin_partition', 'noresume']
        share.session(flags, 'header\n', '0:0', swap, str(name))
        for args in ((flags[:-1], 'header', '0:0', swap, str(name)),
                     (flags+['resume=x'], 'header', '0:0', swap, str(name)),
                     (flags, 'header\nswap', '0:0', swap, str(name)),
                     (flags, 'header', '8:55', swap, str(name)),
                     (flags, 'header', '0:0', swap, str(uuid.uuid4())),
                     (flags, 'header', '0:0', swap[:-10]+b'S1SUSPEND\0', str(name))):
            with self.assertRaises(RuntimeError):
                share.session(*args)

    def test_busy_or_full_volume_never_forced(self):
        dev = Path('test')
        with patch.object(share, 'data_rows', return_value=[[]]), patch.object(share, 'run') as call:
            with self.assertRaises(RuntimeError):
                share.release(dev)
            with self.assertRaises(RuntimeError):
                share.attach(dev, {}, create=True)
            call.assert_not_called()
        row = ['1','0','8:53','/Shared',str(share.PUBLIC),'rw,nodev,noexec,nosuid,noatime']
        info = os.stat_result((0, 481, 0, 0, 0, 0, 0, 0, 0, 0))
        with patch.object(share, 'data_rows', return_value=[row]), patch.object(share, 'flag', return_value=0), \
                patch.object(share, 'protected_dir', return_value=info), patch.object(share, 'run') as call:
            share.published(dev, {'inode':481})
            for n, val in ((3, '/'), (4, '/data'), (5, 'rw')):
                old, row[n] = row[n], val
                with self.assertRaises(RuntimeError):
                    share.detach(dev, {'inode':481})
                row[n] = old
            call.assert_not_called()
            call.side_effect = [None, RuntimeError('busy')]
            with self.assertRaisesRegex(RuntimeError, 'busy'):
                share.detach(dev, {'inode':481})
            self.assertEqual([c.args[0] for c in call.call_args_list], ['sync','umount'])
