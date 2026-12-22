"""Stage per-user ARM64 GUI trials on Windows. Do not install any system packages."""
import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile

from scripts import desktop_stage as d

CACHE = d.v.REF / 'gui-lab'
WORK = d.v.REF / 'network' / 'gnome-work'
PACKAGES = """gnome-calculator gnome-font-viewer gnome-text-editor libeditorconfig0 libenchant-2-2 libhunspell-1.7-0 libaspell15 libgtksourceview-5-0 libgtksourceview-5-common libmpfr6 libmpc3 libxss1
libnotify4 libtss2-esys-3.0.2-0t64 libtss2-tcti-device0t64 libtss2-mu-4.0.1-0t64 libtss2-sys1t64 libtss2-rc0t64 libtss2-tctildr0t64 libtss2-tcti-cmd0t64 libtss2-tcti-mssim0t64 libtss2-tcti-swtpm0t64 xdg-utils""".split()
CHATGPT = 'https://persistent.oaistatic.com/codex-app-prod/linux/deb/latest/chatgpt_arm64.deb'


def build():
    CACHE.mkdir(exist_ok=True)
    WORK.mkdir(exist_ok=True)
    records = d.net.inputs(PACKAGES)
    bundle = CACHE / 'gui-ubuntu.tar'
    with tarfile.open(bundle, 'w') as archive:
        for name, rec in sorted(records.items()):
            path = CACHE / Path(rec['Filename']).name
            d.obtain(path, rec['Filename'], rec['SHA256'], True)
            d.net.verify(path, rec)
            item = tarfile.TarInfo(name + '.deb')
            item.size = path.stat().st_size
            with path.open('rb') as src:
                archive.addfile(item, src)
    sha = hashlib.sha256(bundle.read_bytes()).hexdigest()
    file = WORK / ('gui-' + sha[:12] + '.tar')
    if not file.exists():
        with file.open('xb') as target:
            target.write(bundle.read_bytes())
    d.v.require(hashlib.sha256(file.read_bytes()).hexdigest() == sha, 'staged file changed')
    print(file.name, sha)
    (CACHE/'packages.json').write_text(json.dumps(records, indent=2))


def verify_index(src):
    # Read the release public key as data only. Trust starts at the pinned HTTPS artifact.
    with src.open('rb') as f:
        d.v.require(f.read(8) == b'!<arch>\n', 'not a deb')
        for expected in (b'debian-binary', b'control.tar.xz'):
            header = f.read(60)
            length = int(header[48:58])
            d.v.require(header[:16].strip() == expected and length < 1024**2, 'release layout')
            control = f.read(length)
            f.read(length % 2)
    with tarfile.open(fileobj=io.BytesIO(control), mode='r:xz') as t:
        script = t.extractfile('./postinst').read()
    key = re.search(b"SIGNING_KEY_BASE64='([^']+)'", script)[1]
    (CACHE/'official.gpg').write_bytes(base64.b64decode(key, validate=True))
    d.v.check_signature('3BFA0E4AE8B8CC16A2D9BA684A3B4A566C4660E4',
                        'gui-lab/official.gpg', 'gui-lab/InRelease')
    data = (CACHE/'Packages.gz').read_bytes()
    entry = [hashlib.sha256(data).hexdigest(), str(len(data)), 'main/binary-arm64/Packages.gz']
    d.v.require(any(s.split() == entry for s in (CACHE/'InRelease').read_text().splitlines()), 'index hash')
    record, = d.v.packages(gzip.decompress(data).decode())
    d.v.require(record['Package'] == 'chatgpt' and record['Architecture'] == 'arm64', 'app architecture')
    d.net.verify(src, record)


def split_chatgpt():
    # Preverified download. Do not auto-accept a different release at the latest URL.
    src = CACHE / 'chatgpt_arm64.deb'
    with src.open('rb') as f:
        sha = hashlib.file_digest(f, 'sha256').hexdigest()
    d.v.require(sha == '8bc0ba9be59676b2393be3ab9261e293a1af63976dbaca3a4d00d9a930133ba1', 'check release and update digest')
    verify_index(src)
    with src.open('rb') as f:
        index = 0
        while data := f.read(64 * 1024 * 1024):
            dest = WORK / f'chat-{sha[:12]}-{index:02d}.part'
            if not dest.exists():
                with dest.open('xb') as target:
                    target.write(data)
            d.v.require(dest.read_bytes() == data, 'part changed')
            print(dest.name, hashlib.sha256(data).hexdigest())
            index += 1


if __name__ == '__main__':
    build()
