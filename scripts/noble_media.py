"""Authenticate the default Ubuntu Desktop install sources in the official ARM64 ISO."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from scripts import verify_inputs as v

NAME = 'ubuntu-24.04.5-desktop-arm64.iso'
CACHE = v.REF / 'noble-desktop'
BASE = 'https://cdimage.ubuntu.com/ubuntu/releases/24.04/release/'
MIRRORS = ['https://mirrors.' + host + '/ubuntu-cdimage/ubuntu/releases/24.04/release/'
           for host in ('bfsu.edu.cn', 'tuna.tsinghua.edu.cn')] + [BASE]
# Byte positions in this pressing only. Neither offsets nor HTTPS confer trust.
LAYERS = {
    'minimal.squashfs': (94791680, 1903902720, 'a041643c7f4b33bde728d452cdc08dc039b90795e72b68b29fd018f8e5a996c4'),
    'minimal.zh.squashfs': (3826522112, 16433152, '18c67fd2498251d6d1cdfde468854ad2b079406a1d3c7a2a465bf6e800885c8c'),
}
CHUNK = 2 * 1024**2


def signed():
    v.check_signature(v.CD, 'cdimage.gpg', 'noble-desktop/layer.gpg', 'noble-desktop/layer.sums')
    rows = (CACHE / 'layer.sums').read_text().splitlines()
    for name, (_, _, sha) in LAYERS.items():
        v.require([s for s in rows if s.endswith(' *'+name)] == [sha + ' *' + name], 'unexpected release')


def verify(name, path):
    _, size, sha = LAYERS[name]
    with path.open('rb') as f:
        v.require(path.stat().st_size == size and hashlib.file_digest(f, 'sha256').hexdigest() == sha,
                  'desktop layer mismatch: ' + name)


def part(interval):
    start, end = interval
    target = CACHE / f'range-{start}-{end}.part'
    if target.exists() and target.stat().st_size == end-start:
        return target
    with tempfile.TemporaryDirectory(dir=CACHE) as directory:
        combined = Path(directory) / 'block'
        pos = start
        for i in range(12):
            base = MIRRORS[(start // CHUNK + i) % len(MIRRORS)]
            tmp = Path(directory) / 'download'
            tmp.unlink(missing_ok=True)
            args = ['curl.exe', '-q', '-fsL', '--proto', '=https', '--proto-redir', '=https',
                    '--connect-timeout', '10', '--max-time', '45', '--range', f'{pos}-{end-1}',
                    '--max-filesize', str(end-pos), '-w', '%{response_code}', '-o', tmp, base + NAME]
            result = subprocess.run(args, stdout=subprocess.PIPE)
            if result.returncode not in (0, 18, 28, 56) or result.stdout != b'206' or not tmp.exists():
                continue
            if not 0 < tmp.stat().st_size <= end-pos:
                continue
            with combined.open('ab') as out, tmp.open('rb') as src:
                shutil.copyfileobj(src, out)
                pos = start + out.tell()
            if pos == end:
                combined.replace(target)
                return target
    raise RuntimeError(f'unavailable bytes {start}-{end}')


def main():
    CACHE.mkdir(exist_ok=True)
    if not (CACHE/'layer.gpg').exists() or not (CACHE/'layer.sums').exists():
        data = part((3842955264, 3842958145)).read_bytes()
        (CACHE/'layer.sums').write_bytes(data[:1921])
        (CACHE/'layer.gpg').write_bytes(data[2048:])
    signed()
    with ThreadPoolExecutor(24) as workers:
        for name, (start, size, _) in reversed(LAYERS.items()):
            target = CACHE / name
            if not target.exists():
                spans = [(s, min(s+CHUNK, start+size)) for s in range(start, start+size, CHUNK)]
                with tempfile.TemporaryDirectory(dir=CACHE) as folder:
                    tmp = Path(folder) / name
                    with tmp.open('wb') as out:
                        for i, path in enumerate(workers.map(part, spans)):
                            with path.open('rb') as f:
                                shutil.copyfileobj(f, out)
                            if i % 32 == 0:
                                print(out.tell(), '/', size, flush=True)
                    verify(name, tmp)
                    tmp.replace(target)
            verify(name, target)
            print('Verified', name, flush=True)


if __name__ == '__main__':
    main()
