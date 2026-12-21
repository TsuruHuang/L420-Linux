"""Read-only inspection of the factory L420 boot files, with explicit sudo opt-in."""
import argparse
from collections import Counter
import getpass
import json
import os
import re
import stat
import struct
import subprocess
import sys
import zlib

if __package__:
    from . import collect, boot_archive
else:
    import collect, boot_archive

RELEASE = '5.4.96-arm64-desktop'
SUDO = "LC_ALL=C /usr/bin/sudo -k -S -p '' "
DIRS = ('/boot', '/boot/grub', '/boot/efi/EFI', '/boot/efi/EFI/BOOT')
NAMES = re.compile(r'(?i)(?:grub|EFI|BOOT|deepin|uos|Huawei|grubenv|custom\.cfg|grub\.cfg|'
                   r'(?:grub|boot|shim|mm|fb)aa64\.efi|'
                   r'(?:vmlinuz|config|initrd\.img)(?:-5\.4\.96-arm64-desktop)?(?:\.old)?)')


EFI = DIRS[3]
KERNEL = "/boot/vmlinuz-" + RELEASE
INITRD = "/boot/initrd.img-" + RELEASE
MENU = "/boot/grub/grub.cfg"
ENV = "/boot/grub/grubenv"
STUB = EFI + "/grub.cfg"
FILES = (STUB, MENU, ENV, EFI + "/grubaa64.efi", EFI + "/bootaa64.efi", KERNEL, INITRD)


def read_checked(run):
    """Only regular files at fixed paths. Split the stream by size and check each hash."""
    paths = ' '.join(FILES)
    rows = run(SUDO + "-- /usr/bin/stat -c '%f %s' -- " + paths).splitlines()
    stat_rows = [r for r in rows if re.fullmatch(rb"[0-9a-fA-F]+ [0-9]+", r)]
    if len(stat_rows) != len(FILES):
        raise ValueError(f"unexpected stat output, {len(stat_rows)} valid of {len(rows)}, "
                         f"lengths {[len(r) for r in rows[:12]]}")
    sizes = []
    for row in stat_rows:
        mode, size = row.split()
        if not stat.S_ISREG(int(mode, 16)) or not 0 < int(size) <= 200 * 1024**2:
            raise ValueError("unexpected file type or size")
        sizes.append(int(size))
    if sum(sizes) > 320 * 1024**2:
        raise ValueError("unexpected total size")
    hashes = [r for r in run(SUDO + "-- /usr/bin/sha256sum -- " + paths).splitlines()
              if re.fullmatch(rb'[0-9a-f]{64}  /boot/.*', r)]
    print("Reading verified-size boot files in memory, bytes:", sum(sizes), flush=True)
    raw = run(SUDO + "-- /bin/cat -- " + paths)
    if len(raw) < sum(sizes) or len(hashes) != len(FILES):
        raise ValueError(f"unexpected stream size {len(raw)} or hash count {len(hashes)}")
    # Ignore any session banner only if every resulting file passes its independent hash.
    extra = len(raw) - sum(sizes)
    if extra > 4096 or sizes[0] > 65536:
        raise ValueError('unexpected banner or EFI configuration size')
    pos = next((i for i in range(extra + 1)
                if hashes[0].startswith(collect.digest(raw[i:i + sizes[0]]).encode())), None)
    if pos is None:
        raise ValueError("no verified EFI configuration in transfer")
    if extra:
        print("Filtered session bytes before/after:", pos, extra - pos, flush=True)
    files = {}
    for path, size, row in zip(FILES, sizes, hashes):
        data = raw[pos:pos + size]
        if (collect.digest(data) + "  " + path).encode() != row:
            raise ValueError("changed file or invalid transfer: " + path)
        files[path] = data
        pos += size
    return files
