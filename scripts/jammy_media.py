"""Verify the two pinned Jammy inputs. Read the Pi package database without mounting it."""
from contextlib import contextmanager
from hashlib import file_digest
from pathlib import Path
import struct
import subprocess
import tempfile

from lab.build import CACHE, check
from scripts import verify_inputs as verify
from trial.build import SIGNER

ROOT = verify.REF / 'jammy'
BASE = ROOT / 'release-20261213' / 'ubuntu-22.04-server-cloudimg-arm64-root.tar.xz'
DESKTOP = ROOT / 'desktop-22.04.5' / 'ubuntu-22.04.5-preinstalled-desktop-arm64+raspi.img.xz'
PINS = {
    BASE: (405244364, 'b502c448cfb804293652fd415499d0e70824a10f1c468d1b1739a3691e9d2c41'),
    DESKTOP: (2361375388, '74764944dd4a96bdddd30cf1ffc133ecbe5ebb1d1f2eaa34cd5f8fbb57211c86'),
}


def digest(path):
    with path.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def verified(path):
    size, expected = PINS[path]
    sums = (path.parent / 'SHA256SUMS').relative_to(verify.REF).as_posix()
    key, ring = (SIGNER, 'p3/cloud.gpg') if path == BASE else (verify.CD, 'cdimage.gpg')
    verify.check_signature(key, ring, sums + '.gpg', sums)
    lines = (verify.REF / sums).read_text().splitlines()
    check(path.stat().st_size == size and expected + ' *' + path.name in lines
          and digest(path) == expected, path.name)
    if path == BASE:
        manifest = path.with_suffix('').with_suffix('.manifest')
        check(digest(manifest) + ' *' + manifest.name in lines, 'cloud manifest')
    return path


def root_span(mbr):
    check(len(mbr) == 512 and mbr[-2:] == b'\x55\xaa', 'partition table')
    entries = [(mbr[i+4], *struct.unpack_from('<II', mbr, i+8)) for i in range(446, 510, 16)]
    check(entries == [(12, 2048, 1048576), (131, 1050624, 17020336), (0, 0, 0), (0, 0, 0)],
          'unexpected Pi layout')
    return entries[1][1]*512, entries[1][2]*512


@contextmanager
def desktop_partition():
    # Stream from the signed XZ. Only the filesystem bytes enter a private temp file.
    tool = CACHE / '7z.exe'
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='inspect-') as tmp:
        part = Path(tmp) / 'root.ext4'
        with subprocess.Popen([tool, 'x', '-so', verified(DESKTOP)], stdout=subprocess.PIPE) as proc:
            try:
                start, size = root_span(proc.stdout.read(512))
                pos = 512
                with part.open('xb') as out:
                    while data := proc.stdout.read(4 << 20):
                        out.write(data[max(0, start-pos):max(0, start+size-pos)])
                        pos += len(data)
                check(proc.wait() == 0 and part.stat().st_size == size, 'desktop decompression')
            finally:
                if proc.poll() is None:
                    proc.kill()
        yield part


def desktop_status():
    with desktop_partition() as part:
        return subprocess.check_output([CACHE/'7z.exe', 'x', '-so', '-tExt', part, 'var/lib/dpkg/status'])


def packages(data):
    result = {}
    for fields in verify.packages(data.decode()):
        if fields.get('Status') == 'install ok installed':
            result[fields['Package']] = fields
    return result


if __name__ == '__main__':
    print(verified(BASE).name, 'verified', flush=True)
    db = packages(desktop_status())
    print('Desktop installed packages', len(db))
    for name in ('ubuntu-desktop', 'ubuntu-desktop-raspi', 'gnome-shell', 'gdm3', 'ubuntu-session',
                 'systemd', 'libc6', 'python3', 'linux-image-raspi', 'ubuntu-raspi-settings'):
        print(name, db[name]['Version'], db[name]['Architecture'])
    print('Pi dependencies', db['ubuntu-desktop-raspi']['Depends'])
