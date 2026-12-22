import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from hashlib import sha256

from lab import noble_check
from scripts import noble_media as media


class DesktopSourceTests(unittest.TestCase):
    def test_screen_rejects_blank_and_incomplete_output(self):
        header = b'P6\n800 600\n255\n'
        pixels = bytes(range(256)) * 5625
        self.assertTrue(noble_check.graphical(header + pixels))
        self.assertFalse(noble_check.graphical(header + pixels[:-1]))
        self.assertFalse(noble_check.graphical(header + b'\0' * len(pixels)))
        self.assertFalse(noble_check.graphical(b'P6\n640 480\n255\n' + pixels[:640*480*3]))

    def test_partial_fetch_resumes_at_next_byte(self):
        def curl(args, stdout):
            span = args[args.index('--range')+1]
            pieces = {'123-126': (28, b'ab'), '125-126': (0, b'cd')}
            rc, data = pieces[span]
            args[args.index('-o')+1].write_bytes(data)
            return media.subprocess.CompletedProcess(args, rc, b'206')
        with tempfile.TemporaryDirectory() as tmp, patch.object(media, 'CACHE', Path(tmp)):
            with patch.object(media.subprocess, 'run', side_effect=curl) as request:
                self.assertEqual(media.part((123, 127)).read_bytes(), b'abcd')
                self.assertEqual(media.part((123, 127)).read_bytes(), b'abcd')
                self.assertEqual(request.call_count, 2)

    def test_installed_readback_detaches_sources(self):
        for readback in (False, True):
            cmd = noble_check.command(False, True, readback)
            disks = [cmd[i+1] for i, arg in enumerate(cmd) if arg == '-drive']
            self.assertEqual(disks[0], 'file=target.raw,if=none,format=raw,id=target')
            self.assertEqual(len(disks), 1 if readback else 3)
            self.assertTrue(all(d.endswith('readonly=on') for d in disks[1:]))
            self.assertEqual(cmd[cmd.index('-nic')+1], 'none')
            self.assertIn('readback' if readback else 'first_boot', cmd[cmd.index('-append')+1])
        installer = (noble_check.build.LAB/'noble_install.sh').read_text()
        for guard in ('linux,dummy-virt', 'first_boot', 'NOBLE-LAB-ONLY-DISK', '9663676416'):
            self.assertLess(installer.index(guard), installer.index('mke2fs'))
        self.assertNotIn('umount -l', (noble_check.build.LAB/'noble_shutdown.sh').read_text())

    def test_authenticated_size_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'layer'
            with patch.object(media, 'LAYERS', {'layer': (0, 4, sha256(b'abcd').hexdigest())}):
                p.write_bytes(b'abcd')
                media.verify('layer', p)
                for data in (b'abc', b'abce', b'abcde'):
                    p.write_bytes(data)
                    with self.assertRaises(ValueError):
                        media.verify('layer', p)

    def test_signed_layer_selection(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(media.v, 'check_signature') as verify:
            with patch.object(media, 'CACHE', Path(tmp)):
                target = Path(tmp)/'layer.sums'
                rows = [sha+' *'+name+'\n' for name, (_, _, sha) in media.LAYERS.items()]
                target.write_text(''.join(rows))
                media.signed()
                verify.assert_called_once_with(media.v.CD, 'cdimage.gpg', 'noble-desktop/layer.gpg',
                                               'noble-desktop/layer.sums')
                for invalid in (rows[0], ''.join(rows)*2, ''.join(rows).replace('minimal.', 'live.')):
                    target.write_text(invalid)
                    with self.assertRaises(ValueError):
                        media.signed()

    def test_guest_is_disposable(self):
        for seat in (False, True):
            cmd = noble_check.command(seat)
            self.assertEqual(cmd[cmd.index('-nic')+1], 'none')
            self.assertIn('-nodefaults', cmd)
            self.assertIn('-no-user-config', cmd)
            self.assertIn(' noresume ', cmd[cmd.index('-append')+1])
            self.assertNotIn('-netdev', cmd)
            self.assertNotIn('-virtfs', cmd)
            disks = [cmd[i+1] for i, arg in enumerate(cmd) if arg == '-drive']
            self.assertEqual(len(disks), 0 if seat else 2)
            for disk in disks:
                self.assertRegex(disk, r'^file=\.\./minimal(\.zh)?\.squashfs,if=none,format=raw,id=(base|zh),readonly=on$')
        init = (noble_check.build.LAB/'noble_init.sh').read_text()
        for guard in ('linux,dummy-virt', 'blockdev --getro', 'chmod 000 usr/sbin/wpa_supplicant'):
            self.assertLess(init.index(guard), init.index('exec switch_root'))
