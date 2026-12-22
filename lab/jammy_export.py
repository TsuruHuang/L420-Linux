"""Export the pinned pre-login system only. No writable access to the source file."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile

from lab import build, noble_check
from lab.build import check
from scripts.jammy_media import ROOT, digest

SOURCE = ROOT/'build-recheck-epyf7jbs'/'target.raw'


def export():
    noble_check.verified_assets()
    evidence = json.loads((build.LAB.parent/'evidence/jammy-apt.json').read_text())
    check(SOURCE.resolve() == SOURCE and digest(SOURCE) == evidence['rechecked_fixture_sha256'], 'source changed')
    return export_disk(SOURCE)


def export_disk(source):
    import re
    noble_check.verified_assets()
    check(source.resolve() == source and source.parent.parent == ROOT
          and re.fullmatch(r'build-(recheck-)?[a-z0-9_-]+', source.parent.name)
          and source.name == 'target.raw' and source.is_file()
          and source.stat().st_nlink == 1 and source.stat().st_size == 9*1024**3, 'lab source')
    folder = Path(tempfile.mkdtemp(dir=ROOT, prefix='export-'))
    print(folder.name, flush=True)
    dest = folder/'jammy.squashfs'
    with dest.open('xb') as f:
        f.write(b'JAMMY-EXPORT-EMPTY')
        f.truncate(4*1024**3)
    c = build.Cpio()
    c.add('export', (build.LAB/'jammy_export.sh').read_bytes().replace(b'\r\n', b'\n'))
    c.add('TRAILER!!!', mode=0)
    (folder/'lab.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
    cmd = noble_check.command(False, True, True)
    cmd[cmd.index('-append')+1] = 'console=ttyAMA0 loglevel=4 noresume jammy_export rdinit=/export'
    cmd[cmd.index('-drive')+1] = f'file=../{source.parent.name}/target.raw,if=none,format=raw,id=target,readonly=on'
    cmd += ['-drive','file=jammy.squashfs,if=none,format=raw,id=export',
            '-device','virtio-blk-pci,drive=export']
    subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=2400, check=True)
    log = (folder/'console.log').read_bytes()
    check(b'JAMMY-EXPORTED' in log and b'LAB-FAILED' not in log, log[-650:])
    with dest.open('r+b') as f:
        header = f.read(96)
        length, = struct.unpack_from('<Q', header, 40)
        check(header[:4] == b'hsqs' and 512*1024**2 < length < 4*1024**3, 'squashfs')
        f.truncate((length+4095)//4096*4096)
    print(dest.stat().st_size, digest(dest), flush=True)
    return dest


if __name__ == '__main__':
    export()
