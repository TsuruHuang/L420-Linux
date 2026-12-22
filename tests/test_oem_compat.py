"""No real media or vendor content. All maps and lab identifiers are synthetic."""
import struct
import unittest
import zlib

from lab import oem_compat as lab
from probes.oem_compat import part_report
from scripts.partition_plan import geometry


def synthetic(overflow):
    raw = bytearray(106)
    raw[:15] = b'partclone-image'
    raw[30:41] = b'0002\xde\xc0EXTFS'
    blocks = 25 << 18
    struct.pack_into('<QQQQI',raw,52,25<<30,blocks,2,2,4096)
    struct.pack_into('<IHHHHIBB',raw,88,18,2,64,32,4,256,1,1)
    bits = bytearray(blocks//8)
    bits[0] = 1
    pos = (12 << 18) - (0 if overflow else 1)
    bits[pos//8] = 1 << (pos%8)

    def protect(buf):
        return bytes(buf) + struct.pack('<I',zlib.crc32(buf)^0xffffffff)

    return b'synthetic offset' + protect(raw) + protect(bits)


class OemTests(unittest.TestCase):
    def test_boundary(self):
        for overflow in (True,False):
            data = part_report(synthetic(overflow))
            self.assertTrue(data['head_crc'] and data['map_verified'])
            self.assertEqual(data['beyond_12g'],int(overflow))
            self.assertEqual(data['last_byte_exclusive'],(12<<30)+4096*int(overflow))

    def test_reject_bad_map(self):
        buf = bytearray(synthetic(True))
        buf[buf.index(b'partclone-image')+106] ^= 1
        self.assertFalse(part_report(bytes(buf)).get('map_verified',False))
        buf = bytearray(synthetic(True))
        buf[-1] ^= 1
        self.assertFalse(part_report(bytes(buf)).get('map_verified',False))
        self.assertNotIn('last_byte_exclusive',part_report(b'partclone-image'))
        self.assertFalse(part_report(b'other')['partclone'])

    def test_target(self):
        self.assertEqual(geometry(lab.headers(),lab.SIZE//4096),lab.parts())
        self.assertEqual(lab.SIZES,(300,1536,12288,12288,391034,12288,8192,49152))
        self.assertEqual(tuple(i+1 for i,_ in sorted(enumerate(lab.parts()),key=lambda t:t[1])),lab.ORDER)
        for test in ('pair','hibernate'):
            script = lab.phase(test)
            self.assertIn(lab.TAG,script)
            self.assertIn(b'linux,dummy-virt',script)
            self.assertNotIn(b'/dev/sd',script)
            self.assertNotIn(b'FILL_BYTES',script)
            self.assertEqual(b'mkswap' in script,test=='hibernate')
            self.assertEqual(b'rsync -axX --delete-after' in script,test=='pair')
            self.assertEqual(script.count(b'/start)" = '),8)
        with self.assertRaises(ValueError):
            lab.phase('other')
