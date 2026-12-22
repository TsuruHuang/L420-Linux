"""Windows host only. Stage verified upstream inputs, never finished L420 media."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote
from urllib.request import urlopen
import venv
import zipfile

from scripts import verify_inputs

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT/'references'
WHEELS = 'factory-win/wheelhouse/'
DEBS = 'jammy/archive/debs/'
KEYRING = 'verifyhome/ubuntu-archive-keyring.gpg'
LOCKS = {
    'jammy-lock': '59f44ca490650b926e114c9e0c727628aa3cbbd5165dd0232a2963c610cc21ba',
    'rebuild-inputs': '2688df7843093249de7526494b30fe1da9522687a8d99507541352cc9cb37763',
    'rebuild-tools': 'e80db5a50342326537fb98b5cf2b73dc82141abcd750a25233bdd074031004b2',
}
PORTS = 'https://ports.ubuntu.com/ubuntu-ports/'
SNAPSHOT = 'https://snapshot.ubuntu.com/ubuntu/'
CLOUD = 'https://cloud-images.ubuntu.com/'
CLOUD_KEY = 'D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81'
ARCHIVE = 'L420-build-inputs-rc1.zip'


def check(ok, message):
    if not ok:
        raise ValueError(message)


def evidence(stem):
    data = (ROOT/'evidence'/(stem+'.json')).read_bytes()
    if stem in LOCKS:
        check(hashlib.sha256(data).hexdigest() == LOCKS[stem], 'lock file changed: '+stem)
    return json.loads(data)


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def regular(path):
    check(path.is_file() and path.resolve() == path.absolute(), 'not a regular local file: '+path.name)


def verify(path, spec):
    regular(path)
    check(path.stat().st_size == spec[0] and digest(path) == spec[1], 'wrong input: '+path.name)


def path_in(folder, name):
    path = folder/name
    check(folder.is_absolute() and path.is_relative_to(folder) and '..' not in path.parts
          and path.resolve() == path and ':' not in name and '\\' not in name,
          'unsafe path: '+name)
    return path


def records():
    fixed = evidence('rebuild-inputs')
    pkgs = evidence('jammy-lock')
    audit = evidence('jammy-apt')
    lines = sorted(f'{sha}  {name}\n' for name, (_, sha, _) in pkgs.items())
    check(len(pkgs) == audit['deb_count'] and sum(v[0] for v in pkgs.values()) == audit['deb_bytes']
          and hashlib.sha256(''.join(lines).encode()).hexdigest() == audit['deb_manifest_sha256'],
          'APT package selection')
    required = re.findall(r'--hash=sha256:([a-f0-9]{64})', '\n'.join(
        (ROOT/f).read_text(encoding='utf8') for f in ('scripts/factory-windows.txt', 'requirements-dev.txt')))
    check(sorted(required) == sorted(h for n, (_, h) in fixed.items() if n.startswith(WHEELS)),
          'Windows wheel selection')
    fixed.update({DEBS+name: info[:2] for name, info in pkgs.items()})
    for name in fixed:
        path_in(REF, name)
    return fixed


def mirrors():
    # Archive snapshots are candidates. Only the exact locked bytes are accepted.
    candidates = {}
    p2 = evidence('phase2-inputs')
    for name in p2['base']:
        candidates[name] = ['https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release/'+name]
    candidates['p2/7zip.exe'] = ['https://github.com/ip7z/7zip/releases/download/26.06/7z2606-x64.exe']
    candidates['p2/qemu.exe'] = ['https://qemu.weilnetz.de/w64/qemu-w64-setup-20261213.exe']
    for name, meta in p2['packages'].items():
        rel = meta['Filename']
        candidates['p2/debs/'+name+'.deb'] = [PORTS+rel, SNAPSHOT+'20261216T050000Z/'+rel]
    for meta in evidence('offline-net')['manifest']['packages'].values():
        rel = meta['Filename']
        candidates['offline-net/'+Path(rel).name] = [PORTS+rel, SNAPSHOT+'20261216T120000Z/'+rel]
    for name, (_, _, rel) in evidence('jammy-lock').items():
        candidates[DEBS+name] = [PORTS+rel, SNAPSHOT+'20261218T040000Z/'+rel]
    for name, (_, sha) in evidence('rebuild-inputs').items():
        leaf = name.split('/')[-1]
        if name == 'p3/cloud.gpg':
            candidates[name] = ['https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x'+CLOUD_KEY]
        elif name.startswith('p3/'):
            candidates[name] = [CLOUD+'minimal/releases/noble/'+release+'/'+leaf
                                for release in ('release-20261211', 'release')]
        elif name.startswith('jammy/release-'):
            candidates[name] = [CLOUD+'releases/jammy/release-20261213/'+leaf]
        elif name.startswith('jammy/archive/'):
            suite = name.split('/')[2]
            rel = 'dists/'+suite+'/'
            if leaf != 'InRelease':
                rel += leaf[:-3]+'/binary-arm64/'
                paths = [rel+'by-hash/SHA256/'+sha, rel+'Packages.xz']
            else:
                paths = [rel+leaf]
            times = (['20261217T210000Z', '20261218T040000Z'] if suite == 'jammy-updates'
                     else ['20261218T040000Z', '20261218T050000Z'])
            candidates[name] = [base+file for base in [*(SNAPSHOT+t+'/' for t in times), PORTS]
                                for file in paths]
        elif name.startswith(WHEELS):
            project, version = leaf.split('-')[:2]
            candidates[name] = ['https://pypi.org/pypi/'+quote(project)+'/'+quote(version)+'/json']
    return candidates


def bounded(src, dest, size):
    with dest.open('xb') as out:
        while data := src.read(1024*1024):
            check(out.tell()+len(data) <= size, 'oversized input')
            out.write(data)
        check(out.tell() == size, 'short input')


def response(url):
    check(url.startswith('https://'), 'HTTPS required')
    stream = urlopen(url, timeout=90)
    if not stream.geturl().startswith('https://'):
        stream.close()
        raise ValueError('insecure redirect')
    return stream


def download(name, urls, tmp, spec):
    for url in urls:
        try:
            if name.startswith(WHEELS):
                with response(url) as info:
                    files = json.loads(info.read(4 << 20))['urls']
                url, = [f['url'] for f in files if f['filename'] == Path(name).name
                        and f['digests']['sha256'] == spec[1]]
            with response(url) as src:
                if name == 'p3/cloud.gpg':
                    armored = src.read(65536).replace(b'\r', b'')
                    key = armored.split(b'\n\n', 1)[-1].split(b'\n=', 1)[0]
                    tmp.write_bytes(base64.b64decode(key))
                else:
                    bounded(src, tmp, spec[0])
            verify(tmp, spec)
            return
        except (OSError, ValueError, KeyError) as exc:
            tmp.unlink(missing_ok=True)
            last = exc
    raise ValueError('No exact upstream copy for '+name+'; supply --cache or --bundle') from last


def stage(specs, cache=None, bundle=None, fetch=False, sources=None):
    """Prefer project and explicit local inputs. A corrupt hit always fails closed."""
    queue = []
    pending = []
    for name, spec in specs.items():
        dest = path_in(REF, name)
        if os.path.lexists(dest):
            verify(dest, spec)
        elif cache and os.path.lexists(path_in(cache, name)):
            queue.append((name, path_in(cache, name)))
        else:
            pending.append(name)
    if bundle:
        regular(bundle)
        with zipfile.ZipFile(bundle) as z:
            check(sorted(z.namelist()) == sorted(specs), 'invalid build input inventory')
            for name in pending:
                entry = z.getinfo(name)
                check(entry.file_size == specs[name][0], 'wrong ZIP size: '+name)
                queue.append((name, entry))
        pending = []
    if not fetch and pending:
        raise ValueError(f'{len(pending)} missing inputs, e.g. '+', '.join(pending[:3])+
                         '. Supply --cache, --bundle or explicitly enable --fetch.')
    urls = (sources or mirrors()) if pending else {}
    print('Verified in place:', len(specs)-len(pending)-len(queue), 'local imports:', len(queue),
          'missing:', len(pending), flush=True)

    def supply(item):
        name, local = item
        spec = specs[name]
        dest = path_in(REF, name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix='input-') as tmp:
            part = Path(tmp)/dest.name
            if isinstance(local, Path):
                regular(local)
                with local.open('rb') as stream:
                    bounded(stream, part, spec[0])
            elif isinstance(local, zipfile.ZipInfo):
                with zipped.open(local) as stream:
                    bounded(stream, part, spec[0])
            elif name == KEYRING:
                base = REF/verify_inputs.BASE
                verify(base, specs[verify_inputs.BASE])
                with tarfile.open(base) as tar:
                    part.write_bytes(verify_inputs.archive_member(tar, '/ubuntu-archive-keyring.gpg'))
            else:
                download(name, urls[name], part, spec)
            verify(part, spec)
            os.link(part, dest)  # Atomic on NTFS, refuses to replace an existing file.
    if bundle:
        with zipfile.ZipFile(bundle) as zipped:
            for item in queue:
                supply(item)
    else:
        for item in queue:
            supply(item)
    # On Windows, resolving a new child while another thread creates a parent
    # can return a transient path. Finish the directory tree before any fetch.
    for directory in {path_in(REF, n).parent for n in pending}:
        directory.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(5) as pool:
        for count, _ in enumerate(pool.map(supply, ((n, None) for n in pending if n != KEYRING)), 1):
            if count % 50 == 0:
                print(count, 'verified downloads', flush=True)
    if KEYRING in pending:
        supply((KEYRING, None))


def save_inputs(specs):
    target = path_in(REF, ARCHIVE)
    with tempfile.TemporaryDirectory(dir=REF) as tmp:
        temp = Path(tmp)/target.name
        with zipfile.ZipFile(temp, 'x') as z:
            for name, spec in sorted(specs.items()):
                src = path_in(REF, name)
                verify(src, spec)
                with src.open('rb') as inp, z.open(zipfile.ZipInfo(name), 'w') as out:
                    shutil.copyfileobj(inp, out, 2 << 20)
        with zipfile.ZipFile(temp) as z:
            check(z.namelist() == sorted(specs), 'input archive inventory')
            for name, spec in specs.items():
                with z.open(name) as f:
                    check(hashlib.file_digest(f, 'sha256').hexdigest() == spec[1], name)
        os.link(temp, target)
    print('Input archive', target, digest(target), flush=True)


def subset(specs, step):
    if step == 'test':
        return {n: pin for n, pin in specs.items() if n.startswith(WHEELS)}
    if step in ('lab', 'ram'):
        names = (WHEELS, 'p2/') if step == 'lab' else (WHEELS, 'p2/', 'p3/')
        return {n: pin for n, pin in specs.items() if n.startswith(names)
                or n == verify_inputs.BASE or (step == 'ram' and n == KEYRING)}
    return specs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step', choices=['inputs', 'test', 'lab', 'ram', 'desktop', 'session', 'check', 'package', 'all'])
    parser.add_argument('--cache', type=Path, help='existing references directory, read only')
    parser.add_argument('--bundle', type=Path, help='raw input ZIP, never an installer')
    parser.add_argument('--fetch', action='store_true', help='allow HTTPS only for missing raw inputs')
    parser.add_argument('--save-inputs', action='store_true', help='write a new offline input ZIP')
    args = parser.parse_args()
    check(sys.platform == 'win32' and sys.version_info[:2] == (3, 12)
          and sys.maxsize > 2**32, 'use 64-bit Windows Python 3.12')
    check(REF.resolve() == REF and ',' not in str(REF), 'use an ordinary checkout without commas')
    REF.mkdir(exist_ok=True)
    specs = records()
    if not args.save_inputs and not args.bundle:
        specs = subset(specs, args.step)
    stage(specs, Path(os.path.abspath(args.cache)) if args.cache else None,
          Path(os.path.abspath(args.bundle)) if args.bundle else None, args.fetch)
    if args.save_inputs:
        save_inputs(specs)
    if args.step == 'session':
        # A separate optional upstream CLI. It never enters either base image.
        name = 'toolkit/codex.tgz'
        from scripts import toolkit
        cache = Path(os.path.abspath(args.cache)) if args.cache else None
        stage({name: [197392908, toolkit.CODEX_SHA]}, cache, fetch=args.fetch,
              sources={name: [toolkit.CODEX]})
    if args.step == 'inputs':
        return
    import tkinter
    check(tkinter.TclVersion and shutil.which('tar'), 'Tk and Windows tar required')
    check(args.step == 'test' or shutil.which('gpgv') or (shutil.which('git') and
          (Path(shutil.which('git')).parent.parent/'usr/bin/gpgv.exe').is_file()),
          'install gpgv or Git for Windows with bundled gpgv')
    with tempfile.TemporaryDirectory(dir=REF, prefix='env-') as tmp:
        venv.create(tmp, with_pip=True)
        python = Path(tmp)/'Scripts/python.exe'
        req = 'requirements-dev.txt' if args.step == 'test' else 'scripts/factory-windows.txt'
        subprocess.run([python, '-I', '-m', 'pip', '--isolated', 'install', '-q', '--no-index',
                        '--disable-pip-version-check', '--no-cache-dir', '--only-binary=:all:',
                        '--require-hashes', '--find-links', REF/WHEELS, '-r', ROOT/req],
                       cwd=ROOT, check=True)
        if args.step == 'test':
            subprocess.run([python, '-B', '-E', '-s', '-X', 'utf8', '-m', 'unittest',
                            'discover', '-s', 'tests'], cwd=ROOT, check=True)
            return
        subprocess.run([python, '-B', '-E', '-s', '-u', '-X', 'utf8', '-m',
                        'scripts.rebuild_project', args.step], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
