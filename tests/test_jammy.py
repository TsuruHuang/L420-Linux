import struct
import unittest
from unittest.mock import patch

from lab import jammy_check, jammy_desktop
from scripts import jammy_host, jammy_media, trial_host
from scripts.boot_archive import members
from trial import jammy_watch as jammy


class JammyTests(unittest.TestCase):
    def test_desktop_isolation(self):
        args = jammy_desktop.command()
        self.assertEqual(args[args.index('-nic')+1], 'none')
        self.assertEqual(args.count('-drive'), 1)
        self.assertEqual(args[args.index('-drive')+1],
                         'file=root.ext4,if=none,format=raw,id=base,readonly=on')
        self.assertIn('noresume', args[args.index('-append')+1].split())
        with patch.object(jammy_desktop.desktop, 'fixture', return_value=b''):
            files = members(jammy_desktop.fixture(''))[1]
        init = files['jammy-init'][1]
        for part in (b'ro,noload', b'overlay', b'mkswap.service', b'swapfile.swap',
                     b'rpi-eeprom-update.service', b'chmod 000 usr/sbin/wpa_supplicant'):
            self.assertIn(part, init)
        self.assertNotIn(b'mkfs', init)
        self.assertIn(b'test ! -e /swapfile', files['noble_check.sh'][1])

    def test_partition_bounds(self):
        mbr = bytearray(512)
        mbr[510:] = b'\x55\xaa'
        for i, values in enumerate(((12, 2048, 1048576), (131, 1050624, 17020336))):
            struct.pack_into('<B3xII', mbr, 450+16*i, *values)
        self.assertEqual(jammy_media.root_span(mbr), (1050624*512, 17020336*512))
        mbr[470] ^= 1
        with self.assertRaises(ValueError):
            jammy_media.root_span(mbr)

    def test_no_lab_payload_in_candidate(self):
        files = jammy.observer()
        self.assertEqual(files['watch.service'], members(jammy.watch.addon())[1]['watch.service'][1])
        self.assertIn(b'test -L /newroot/sbin/init', files['watch-init'])
        self.assertIn(b'kirin_jammy', files['watch.py'])
        self.assertIn(b'read -r answer', files['watch-init'])
        for token in (b'tracefs', b'sleep 300', b'/usr/bin/false', b'kirin_system', b'wpa_supplicant'):
            self.assertNotIn(token, b''.join(files.values()))
        self.assertEqual(jammy_check.overlay('normal'), b'')
        self.assertIn(b'tracefs', members(jammy_check.overlay('trace'))[1]['watch.py'][1])
        self.assertIn(b'sleep 300', members(jammy_check.overlay('waiting'))[1]['watch.service'][1])

    def test_no_false_success(self):
        raw = b'JAMMY seconds 37\nKIRIN CHILD WAITING\nKIRIN CHILD WAITING\nKIRIN RAM ONLY'
        for case in ('failed', 'normal', 'waiting', 'trace'):
            with self.assertRaises(ValueError):
                jammy_check.validate(case, raw)

    def test_append_only(self):
        old = (b'menuentry a {}\n'*3 + b"menuentry 'Ubuntu Service Check RAM' 'kirin-watch' {\n"
               b'linux /kernel ' + jammy.watch.FLAGS.encode() +
               b'\ninitrd /kirin-ubuntu-net.gz /kirin-watch.gz\n}\n')
        with patch.object(jammy_host, 'BASELINE', jammy_host.digest(old)):
            new = jammy_host.menu(old)
            with self.assertRaises(ValueError):
                jammy_host.menu(old + b'\n')
        self.assertTrue(new.startswith(old))
        self.assertEqual(new.count(b'menuentry '), 5)
        self.assertIn(b'initrd /kirin-jammy.gz\n', new[len(old):])
        self.assertNotIn(b'kirin-ubuntu-net', new[len(old):])
        program = trial_host.remote_program('jammy-watch')
        for token in ('checked_stock(spec)', '512*1024*1024', 'data.startswith(MENU.read_bytes())',
                      'old=MENU.read_bytes()[:before[\'size\']]', "data.count(b'menuentry ')==5"):
            self.assertIn(token, program)
        self.assertNotIn('reboot', program)
        self.assertNotIn('kirin-station.gz', program)
