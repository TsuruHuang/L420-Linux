"""Exercise only the Windows host's scratch file lifecycle, without booting a VM."""
from tests.fixtures import scratch
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import jammy_daily as daily


class Scratch(unittest.TestCase):
    def test_lifecycle(self):
        for case in ('pass', 'keep', 'error', 'replaced', 'bad-marker'):
            with self.subTest(case=case), scratch(daily.build.CACHE) as tmp:
                root = Path(tmp)
                base = root/'jammy-z9pqwd6u'
                base.mkdir()
                seed = base/'preview.raw'
                seed.write_bytes(bytes(64*512)+daily.vm.TAG)
                (base/'sha256').write_text(daily.digest(seed))
                def cycle(folder, cfg, boot, password, first):
                    (folder/('reboot.log' if first else 'poweroff.log')).write_text('test')
                    if first:
                        return
                    disk = folder/'target.raw'
                    if case == 'error':
                        raise RuntimeError('mock VM failure')
                    if case == 'replaced':
                        disk.rename(folder/'previous.raw')
                        disk.write_bytes(seed.read_bytes())
                    if case == 'bad-marker':
                        disk.write_bytes(bytes(seed.stat().st_size))
                with (patch.object(daily.build, 'CACHE', root), patch.object(daily.vm, 'CACHE', root),
                      patch.object(daily.vm, 'SIZE', seed.stat().st_size-12288*daily.vm.MIB),
                      patch.object(daily.jammy_shape, 'config', return_value={}),
                      patch.object(daily, 'protected', return_value='fixed'),
                      patch.object(daily.field.old.ram.native.system.home, 'base', return_value=b''),
                      patch.object(daily.field, 'signature', return_value='test'),
                      patch.object(daily, 'cycle', side_effect=cycle)):
                    if case in ('pass','keep'):
                        daily.run(keep_disk=case=='keep')
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            daily.run()
                folder, = base.glob('daily-*')
                self.assertTrue(seed.exists())
                self.assertTrue((folder/'reboot.log').exists())
                self.assertEqual((folder/'target.raw').exists(), case!='pass')
