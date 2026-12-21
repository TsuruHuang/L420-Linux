"""Validate a sealed 4Kn GPT and calculate a split in memory. No device writes."""
import struct
import uuid
from zlib import crc32

B = 4096
MIB = 1 << 20
ROOT_BYTES = 96 << 30
HEADER = struct.Struct('<8sIIIIQQQQ16sQIII')
ENTRY = struct.Struct('<16s16sQQQ72s')
LINUX = uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4').bytes_le


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def geometry(raw, blocks):
    """Check both headers and entry arrays. Return Linux sysfs units (512 bytes)."""
    require(len(raw) == 11*B and raw[510:512] == b'\x55\xaa' and raw[450] == 238
            and struct.unpack_from('<II', raw, 454) == (1, blocks-1)
            and not any(raw[462:510]), 'protective MBR')
    table = raw[2*B:6*B]
    require(table == raw[6*B:10*B], 'GPT copies differ')
    ids = set()
    for off, here, other, array in ((B, 1, blocks-1, 2), (10*B, blocks-1, 1, blocks-5)):
        h = raw[off:off+HEADER.size]
        fields = HEADER.unpack(h)
        require(fields[:3] == (b'EFI PART', 65536, HEADER.size) and
                fields[4:9] == (0, here, other, 6, blocks-6) and
                fields[10:] == (array, 128, 128, crc32(table)) and
                fields[3] == crc32(h[:16]+bytes(4)+h[20:]), 'bad GPT header')
        ids.add(fields[9])
    require(len(ids) == 1 and bytes(16) not in ids, 'GPT disk identity')
    parts = []
    for row in ENTRY.iter_unpack(table):
        kind, unique, start, end, flags, name = row
        if kind == bytes(16):
            require(not any(table[len(parts)*128:]), 'unused GPT entries')
            break
        require(unique not in ids and any(unique) and 6 <= start <= end <= blocks-6,
                'invalid GPT partition')
        ids.add(unique)
        parts.append([start*8, (end-start+1)*8])
    require(len(parts) in (7, 8), 'partition count')
    ordered = sorted(parts)
    require(all(a+n == b for (a, n), (b, _) in zip(ordered, ordered[1:])), 'partition boundaries')
    return parts


def plan(raw, blocks, expected, root_bytes=ROOT_BYTES):
    old = geometry(raw, blocks)
    require(old == expected and len(old) == 7 and old == sorted(old), 'unexpected layout')
    data = ENTRY.unpack_from(raw, 2*B+4*128)
    require(data[0] == LINUX and not data[4] and not any(raw[2*B+7*128:6*B]),
            'Data type, attributes or spare slot')
    start, length = old[4]
    size = root_bytes//512
    require(root_bytes > 0 and root_bytes % MIB == 0 and length > size*2 and
            start % 2048 == length % 2048 == 0, 'unsafe capacity')
    # Append slot 8 to keep Backup and swap at their old numbers and addresses.
    return old[:4] + [[start, length-size]] + old[5:] + [[start+length-size, size]]


def archived():
    import win32crypt
    from scripts.jammy_daily_archive import CACHE
    raw = win32crypt.CryptUnprotectData((CACHE.parent/'gpt-original-4k.dpapi').read_bytes(),
                                       None, None, None, 1)[1]
    return raw


def original():
    from trial.home_build import PARTS
    raw = archived()
    return plan(raw, 510740398080//B, PARTS)


if __name__ == '__main__':
    planned = original()
    print('Verified archived GPT only. Proposed Data MiB:', planned[4][1]//2048,
          'Ubuntu MiB:', planned[7][1]//2048, 'Offline filesystem check and backup pending.')
