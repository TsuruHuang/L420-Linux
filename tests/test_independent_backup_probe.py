"""Synthetic proc, sysfs, block pages and command results. Never touch a real disk."""
import contextlib
import hashlib
import io
import json
from pathlib import PurePosixPath
import stat
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from probes import independent_backup as probe


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ext4(identity, size):
    page = bytearray(4096)
    page[1080:1084] = b'\x53\xef\x01\x00'
    page[1128:1144] = uuid.UUID(identity).bytes
    struct.pack_into('<I', page, 1028, size // 8)
    struct.pack_into('<I', page, 1048, 2)
    return page


class BackupProbeTests(unittest.TestCase):
    def setUp(self):
        parts = [[i * 2048, 2048] for i in range(1, 8)] + [[16384, 96 * 2**21]]
        data, volume, swap = (str(uuid.uuid4()) for _ in range(3))
        cfg = dict(parts=parts, data=data, disk='sdd', swap=swap, volume='')
        files = {
            '/proc/cmdline': 'kirin_data_check kirin_jammy_login noresume',
            '/proc/swaps': 'Filename Type Size Used Priority\n',
            '/sys/power/resume': '0:0',
            '/sys/class/power_supply/AC/online': '1',
            '/sys/class/power_supply/AC/type': 'Mains',
            '/sys/class/power_supply/BAT/online': '1',
            '/sys/class/power_supply/BAT/type': 'Battery',
            '/sys/class/block/sdd/queue/logical_block_size': '4096',
            '/sys/class/block/sdd/size': str(510740398080 // 512),
            '/run/initramfs/etc/kirin/preview.json': json.dumps(cfg),
            '/proc/1/mountinfo': '1 0 0:1 / / rw - overlay overlay rw\n',
            '/proc/42/mountinfo': '',
        }
        names = ['sdd'] + ['sdd' + str(n) for n in range(1, 9)]
        for i, name in enumerate(names):
            prefix = '/sys/class/block/sdd' + ('/' + name if i else '')
            files[prefix+'/ro'] = '1'
            files[prefix+'/dev'] = f'8:{i}'
            if i:
                files[prefix+'/start'], files[prefix+'/size'] = map(str, parts[i-1])
        self.files = files
        self.swap = bytearray(4096)
        self.swap[1036:1052] = uuid.UUID(swap).bytes
        self.swap[-10:] = b'SWAPSPACE2'
        self.images = {
            '/dev/sdd': bytes(11*4096), '/dev/sdd5': ext4(data, parts[4][1]),
            '/dev/sdd7': self.swap, '/dev/sdd8': ext4(volume, parts[7][1]),
        }
        self.assets = {'/kirin-partition.gz': b'root', '/kirin-check8.gz': b'ram',
                       '/grub/custom.cfg': b'menu\n'}
        self.expected = dict(parts=parts, table=digest(self.images['/dev/sdd']), volume=volume,
                             boot={k: digest(v) for k, v in self.assets.items()})

        class Node(PurePosixPath):
            def read_text(self, **kwargs):
                return files[str(self)]

            def read_bytes(self):
                return self.read_text().encode()

            def resolve(self):
                return self

            def lstat(self):
                return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=names.index(self.name))

            def glob(self, pattern):
                if pattern == '*/online':
                    return [self/'BAT/online', self/'AC/online']
                if pattern == 'sdd[0-9]*':
                    return [self/name for name in names[1:]]
                raise AssertionError(pattern)

            def iterdir(self):
                return iter([self/'1', self/'42'] if self.name == 'proc' else [])

        def read_only(dev, mode, buffering):
            self.assertEqual((mode, buffering), ('rb', 0))
            return io.BytesIO(self.images[dev])

        fake_os = SimpleNamespace(getuid=lambda: 0, uname=lambda: SimpleNamespace(release='5.4.96-arm64-desktop'),
                                  major=lambda n: 8, minor=lambda n: n)
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.multiple(probe, Path=Node, expected=self.expected, os=fake_os,
                                           open=read_only, create=True))
        self.runner = stack.enter_context(patch.object(probe.subprocess, 'run', side_effect=self.run_command))
        self.fs_status = 0
        self.marker = b'jammy-independent-1\n'

    def run_command(self, argv, **kwargs):
        status = 0
        if argv[:3] == ('/usr/bin/findmnt', '-nro', 'FSTYPE'):
            result = b'overlay\n'
        elif argv == ('/usr/sbin/e2fsck', '-fn', '/dev/sdd8'):
            result, status = b'', self.fs_status
        elif argv == ('/usr/sbin/debugfs', '-R', 'cat /etc/kirin/partition-v1', '/dev/sdd8'):
            result = self.marker
        else:
            self.assertEqual(argv[:2], ('/usr/sbin/debugfs', '-R'))
            self.assertEqual(argv[-1], '/dev/sdd2')
            self.assertTrue(argv[2].startswith('cat /'))
            result = self.assets[argv[2][4:]]
        self.assertTrue(kwargs['capture_output'])
        return SimpleNamespace(stdout=result, returncode=status)

    def test_silent_preflight_and_rechecks(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            probe.preflight()
        self.assertEqual((out.getvalue(), err.getvalue()), ('', ''))
        self.assertEqual(sum(c.args[0][0].endswith('findmnt') for c in self.runner.call_args_list), 6)

    def test_retired_daily_layout(self):
        self.expected.update(profile='compact-r1',daily_retired=True)
        with patch.object(probe, 'offline'):
            for layer in ('check8','partition','station8'):
                name = '/kirin-'+layer+'-r1.gz'
                self.assets[name] = layer.encode()
                self.expected['boot'][name] = digest(self.assets[name])
            probe.preflight()
            self.expected['daily_retired'] = False
            with self.assertRaisesRegex(RuntimeError, 'missing resized'):
                probe.preflight()
            self.expected['daily_retired'] = True
            self.expected['boot']['/kirin-daily.gz'] = digest(b'old')
            with self.assertRaisesRegex(RuntimeError, 'obsolete'):
                probe.preflight()

    def test_refuse_live_or_busy_state(self):
        for key, value in (
            ('/proc/cmdline', 'kirin_partition kirin_jammy_login noresume'),
            ('/sys/class/power_supply/AC/online', '0'),
            ('/sys/class/power_supply/AC/type', 'Battery'),
            ('/sys/power/resume', '8:7'), ('/proc/swaps', 'header\nactive\n'),
            ('/proc/42/mountinfo', '18 0 8:8 / /other rw - ext4 /dev/root rw'),
            ('/sys/class/block/sdd/sdd8/ro', '0'), ('/sys/class/block/sdd/sdd2/ro', '0'),
            ('/sys/class/block/sdd/sdd5/start', '123'), ('/sys/class/block/sdd/sdd8/size', '1'),
        ):
            with self.subTest(key=key), patch.dict(self.files, {key: value}), self.assertRaises(RuntimeError):
                probe.offline()

    def test_reject_changed_images(self):
        for dev, offset in (('sdd', 0), ('sdd', -1), ('sdd5', 1128), ('sdd7', 1036), ('sdd8', 1128),
                            ('sdd8', 1082), ('sdd8', 1428), ('sdd8', 1028)):
            key = '/dev/' + dev
            altered = bytearray(self.images[key])
            altered[offset] ^= 1
            with self.subTest(dev=dev, offset=offset), patch.dict(self.images, {key: altered}), \
                    self.assertRaises(RuntimeError):
                probe.offline()

    def test_reject_failed_fsck_and_untrusted_assets(self):
        self.fs_status = 4
        with self.assertRaises(RuntimeError):
            probe.preflight()
        self.fs_status = 0
        self.marker = b'other\n'
        with self.assertRaisesRegex(RuntimeError, 'marker'):
            probe.preflight()
        self.marker = b'jammy-independent-1\n'
        for path in ('/../boot', '/foo\nbar', '/foo;bar', '/foo/../bar'):
            with patch.dict(self.expected['boot'], {path: 'a'*64}), self.assertRaisesRegex(RuntimeError, 'record'):
                probe.preflight()
        self.assets['/grub/custom.cfg'] = b'menu'
        with self.assertRaisesRegex(RuntimeError, 'asset mismatch'):
            probe.preflight()
