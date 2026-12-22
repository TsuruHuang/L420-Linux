from tests.fixtures import scratch
import hashlib
import io
from pathlib import Path
import struct
import unittest
import uuid

import zstandard
from scripts import independent_backup as b


class BackupTests(unittest.TestCase):
    def test_modes_are_separate(self):
        dry = b.source({}, False)
        live = b.source({}, True)
        self.assertNotIn(b'e2image', dry)
        self.assertIn(b'check = _require\n', live)
        self.assertLess(live.index(b'\npreflight()\n'), live.index(b'CHECK8-READY'))
        self.assertLess(live.index(b'CHECK8-READY'), live.index(b'for n in (8,2,1):'))
        self.assertIn(b'for n in (8,2,1):', live)
        self.assertEqual(live.count(b'if n==8:'), 2)
        self.assertIn(b"'-ra'", live)
        self.assertEqual(b.archive.ORDER, (5, 2, 1))
        for text in (b"'rw'", b"'rb+'", b"'/usr/bin/mount'", b'sfdisk', b'mkfs', b'reboot'):
            self.assertNotIn(text, live)

    def test_current_backup_includes_data_and_checks_both_identities(self):
        root,data = uuid.uuid4(),uuid.uuid4()
        parts = [[n*8,8] for n in range(1,9)]
        expected = dict(include_data=True,volume=str(root),data=str(data),parts=parts)
        source = b.source(expected,True)
        self.assertIn(b'for n in (8,5,2,1):',source)
        self.assertEqual(source.count(b'if n in (8,5):'),2)
        self.assertIn(b"'-fn','/dev/sdd5'",source)
        self.assertNotIn(b'e2image',b.source(expected,False))
        with scratch(b.archive.HERE/'references') as path:
            folder=Path(path)
            specs=[]
            for n in b.CURRENT_ORDER:
                raw=bytearray(4096)
                if n==1:
                    raw[510:512],raw[82:90],raw[11:13]=b'\x55\xaa',b'FAT32   ',b'\0\x10'
                else:
                    raw[1080:1082]=b'\x53\xef'
                    raw[1128:1144]=(root if n==8 else data).bytes
                block=zstandard.ZstdCompressor(write_checksum=True).compress(raw)
                wire=struct.pack('>I',len(block))+block+bytes(4)+hashlib.sha256(block).digest()
                specs.append(b.archive.receive(io.BytesIO(wire),folder,n,len(raw)))
            b.verify_data(folder,specs,expected,initial=True)
            b.verify_data(folder,specs,expected)
            for key in ('volume','data'):
                with self.assertRaises(ValueError):
                    b.verify_data(folder,specs,dict(expected,**{key:str(uuid.uuid4())}))
            with self.assertRaises(ValueError):
                b.verify_data(folder,[s for s in specs if s['number']!=5],expected)

    def test_simulated_eight_slot_restore(self):
        # Synthetic 4 KiB slots only. Nothing in this test accepts a device or existing file.
        identity = uuid.uuid4()
        parts = [[i * 8, 8] for i in range(1, 9)]
        expected = dict(volume=str(identity), parts=parts)
        disk = bytearray(b'x' * 40960)
        for n in (2, 8):
            start = n * 4096
            disk[start+1080:start+1082] = b'\x53\xef'
            disk[start+1128:start+1144] = identity.bytes
        disk[4096+11:4096+13] = b'\0\x10'
        disk[4096+82:4096+90] = b'FAT32   '
        disk[4096+510:4096+512] = b'\x55\xaa'
        original = bytes(disk)
        with scratch(b.archive.HERE / 'references') as path:
            folder = Path(path)
            specs = []
            for n in b.ORDER:
                raw = original[n * 4096:(n+1) * 4096]
                blob = zstandard.ZstdCompressor(write_checksum=True).compress(raw)
                wire = struct.pack('>I', len(blob)) + blob + bytes(4) + hashlib.sha256(blob).digest()
                specs.append(b.archive.receive(io.BytesIO(wire), folder, n, len(raw)))
            b.verify_data(folder, specs, expected, initial=True)
            b.verify_data(folder, specs, expected)
            for invalid in (specs[:-1], list(reversed(specs)),
                            [dict(specs[0], decoded_sha256='f'*64), *specs[1:]]):
                with self.assertRaises(ValueError):
                    b.verify_data(folder, invalid, expected)
            with self.assertRaises(ValueError):
                b.verify_data(folder, specs, dict(expected, volume=str(uuid.uuid4())))
            disk[8*4096:9*4096] = bytes(4096)
            restored = io.BytesIO()
            b.archive.unpack(folder, specs[0], restored)
            disk[8*4096:9*4096] = restored.getvalue()
            self.assertEqual(bytes(disk), original)
            (folder / '8-000000.dpapi').unlink()
            with self.assertRaises(ValueError):
                b.verify_data(folder, specs, expected)
