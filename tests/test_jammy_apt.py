import unittest
from hashlib import sha256
from pathlib import Path
import tempfile
from unittest.mock import patch

from lab import jammy_apt as apt, jammy_persistent as session
from scripts import jammy_archive as archive
from scripts.boot_archive import members


class JammyAptTests(unittest.TestCase):
    line = ("'https://ports.ubuntu.com/ubuntu-ports/pool/main/a/a/a_1%7e2_arm64.deb' "
            "a_1%3a1~2_arm64.deb 200 MD5Sum:ignored\nJAMMY-PLAN\n")

    def test_package_paths(self):
        self.assertEqual(archive.requests_from_plan(self.line), {
            'pool/main/a/a/a_1~2_arm64.deb': ('a_1%3a1~2_arm64.deb', 200)})
        for text in (self.line.replace('pool/main', 'pool/%2e%2e'),
                     self.line.replace('ports.ubuntu.com', 'example.org'),
                     self.line.replace(' a_', ' ../a_'),
                     self.line.replace('JAMMY-PLAN', 'LAB-FAILED'), self.line * 2):
            with self.assertRaises(ValueError):
                archive.requests_from_plan(text)

    def test_virtual_hardware(self):
        for cmd in (apt.command(), apt.command(False), session.command(True), session.command(False)):
            self.assertEqual(cmd[cmd.index('-nic')+1], 'none')
            self.assertIn('noresume', cmd[cmd.index('-append')+1].split())
            self.assertNotIn('-virtfs', cmd)
        self.assertEqual(apt.command().count('-drive'), 1)
        self.assertIn('readonly=on', apt.command()[apt.command().index('-drive')+1])
        self.assertEqual(apt.command(False).count('-drive'), 3)
        for second in (False, True):
            cmd = session.command(second)
            self.assertEqual(cmd.count('-drive'), 1)
            self.assertEqual(cmd[cmd.index('-drive')+1], 'file=target.raw,if=none,format=raw,id=target')

    def test_cache_must_match_signed_size_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'file.deb'
            path.write_bytes(b'local')
            checksum = sha256(b'local').hexdigest()
            archive.fetch(path, [], 5, checksum)
            for size, digest in [(4, checksum), (5, '0'*64)]:
                with self.assertRaises(ValueError):
                    archive.fetch(path, [], size, digest)

    def test_reject_unsigned_package(self):
        with patch.object(archive, 'indexes', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'unverified dependency'):
                archive.resolve(self.line)

    def test_audit_and_close(self):
        body = apt.script('jammy_install.sh')
        self.assertIn(b'audit=$(rootcmd /usr/bin/dpkg --audit)', body)
        self.assertIn(b'cd /\n    while sleep', body)
        self.assertLess(body.index(b'wait "$progress"'), body.index(b'umount /newroot'))
        copy = apt.script('jammy_recheck.sh')
        self.assertIn(b'linux,dummy-virt', copy)
        self.assertIn(b'NobleTestDisk', copy)
        self.assertNotIn(b'mke2fs', copy)

    def test_protected_install(self):
        storage = apt.storage()
        self.assertLess(storage.index(b'NOBLE-LAB-ONLY-DISK'), storage.index(b'mke2fs'))
        self.assertIn(b'linux,dummy-virt', storage)
        self.assertIn(b'unpack /dev/vdb /stage/.desktop', storage)
        body = apt.script('jammy_install.sh')
        for token in (b'--no-download', b'--no-remove', b'policy-rc.d', b'chmod 000 usr/sbin/wpa_supplicant',
                      b'cloud-init.disabled', b'swapfile.swap', b'e2fsck -fn'):
            self.assertIn(token, body)
        self.assertNotIn(b'--allow-unauthenticated', body)

    def test_existing_disk_only(self):
        with patch.object(session.desktop, 'fixture', return_value=b''):
            files = members(session.fixture('', second=True))[1]
        self.assertNotIn('codex.tgz', files)
        self.assertNotIn('vm-modules.tar', files)
        self.assertIn(b'/sbin/depmod -a "$(uname -r)"', files['jammy-desktop'][1])
        for part in (b'mke2fs', b'fallocate', b'/dev/vdb', b'unpack '):
            self.assertNotIn(part, files['open-existing'][1])
        self.assertIn(b'! -x usr/sbin/wpa_supplicant', files['jammy-desktop'][1])
        self.assertIn(b'000 /sbin/wpa_supplicant', files['jammy-desktop'][1])
        self.assertIn(b'chroot /newroot /usr/bin/test -x /sbin/init', files['jammy-desktop'][1])
        self.assertIn(b'JAMMY-READBACK', files['noble_check.sh'][1])
        self.assertIn(b'--no-download --no-remove', files['noble_check.sh'][1])
        shutdown = files['shutdown'][1]
        self.assertLess(shutdown.index(b'findmnt -nro SOURCE -M "$src"'), shutdown.index(b'mount --move'))
        self.assertLess(shutdown.index(b'mount --move'), shutdown.index(b'umount --recursive'))
        self.assertIn(b'e2fsck -fn "$outer"', shutdown)
