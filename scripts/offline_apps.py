"""Selected offline app updates. Windows verifies publisher signatures and package hashes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import getpass
import hashlib
import json
import lzma
from pathlib import Path
import re
import shlex
import shutil
import subprocess as sp
import sys
import tempfile

import requests
import urllib3
from lab.build import check
from scripts import jammy_archive as archive, verify_inputs as verify

CACHE = archive.CACHE / 'offline-apps'
MOZILLA = 'https://packages.mozilla.org/apt/'
SIGNER = '35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3'


def download(path, urls, size, sha):
    def valid(file):
        return file.is_file() and file.stat().st_size == size and archive.digest(file) == sha
    if path.exists():
        check(valid(path), 'corrupt cache entry')
        return
    chunk = 2 << 20

    def part(start):
        end = min(start + chunk, size) - 1
        for url in urls * 3:
            try:
                with requests.get(url, headers={'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'},
                                  timeout=(8, 25), stream=True) as r:
                    if r.status_code == 206 and r.headers.get('Content-Range') == f'bytes {start}-{end}/{size}':
                        data = r.raw.read(end-start+2)
                        if len(data) == end-start+1:
                            return data
                    elif r.status_code == 200 and size <= chunk:
                        data = r.raw.read(size+1)
                        if len(data) == size:
                            return data
            except (requests.RequestException, OSError, urllib3.exceptions.HTTPError):
                pass
        raise RuntimeError(f'failed to fetch range {start}-{end}')

    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        out = Path(tmp)/'download'
        with ThreadPoolExecutor(5) as pool, out.open('xb') as f:
            for block in pool.map(part, range(0, size, chunk)):
                f.write(block)
        check(valid(out), 'package checksum')
        out.replace(path)


def release(path, suite, key, signer):
    verify.check_signature(signer, key, path.relative_to(verify.REF).as_posix())
    data = path.read_text('utf8')
    check('Suite: ' + suite in data.splitlines(), 'wrong suite')
    stamp, = [parsedate_to_datetime(s[6:]) for s in data.splitlines() if s.startswith('Date: ')]
    age = datetime.now(timezone.utc) - stamp
    check(-timedelta(minutes=15) <= age <= timedelta(days=7), 'stale signed index')
    return data.split('\nSHA256:\n', 1)[1].split('\n-----', 1)[0]


def index_meta(hashes, name):
    sha, size, _ = next(line.split() for line in hashes.splitlines() if line.endswith(' ' + name))
    check(re.fullmatch('[0-9a-f]{64}', sha) and 0 < int(size) < 40 << 20, 'unexpected index')
    return int(size), sha


def mozilla(folder):
    ring = folder/'mozilla.gpg'
    key = folder/'signing.asc'
    index = folder/'InRelease'
    if not key.exists():
        archive.fetch(key, [MOZILLA+'repo-signing-key.gpg'])
    if not ring.exists():
        gpg = shutil.which('gpg') or Path(shutil.which('git')).parent.parent/'usr/bin/gpg.exe'
        sp.run([gpg, '--batch', '-o', ring.name, '--dearmor', key.name], cwd=folder, check=True)
    if not index.exists():
        archive.fetch(index, [MOZILLA+'dists/mozilla/InRelease'])
    hashes = release(index, 'mozilla', ring.relative_to(verify.REF).as_posix(), SIGNER)
    name = 'main/binary-arm64/Packages'
    path = folder/'Packages'
    archive.fetch(path, [MOZILLA+'dists/mozilla/'+name], *index_meta(hashes, name))
    return [p for p in verify.packages(path.read_text('utf8')) if p['Package'] == 'firefox']


def ubuntu(folder, suite, component):
    if suite == 'jammy':
        path = archive.index(suite, component, archive.release(suite))[2]
    else:
        root = folder/suite
        root.mkdir(exist_ok=True)
        mirrors = [m+'dists/'+suite+'/' for m in archive.MIRRORS]
        index = root/'InRelease'
        if not index.exists():
            archive.fetch(index, [m+'InRelease' for m in mirrors])
        hashes = release(index, suite, 'ubuntu-archive-keyring.gpg', verify.ARCHIVE)
        prefix = component+'/binary-arm64/'
        size, sha = index_meta(hashes, prefix+'Packages.xz')
        path = root/(component+'.xz')
        archive.fetch(path, [m+prefix+suffix for m in mirrors
                             for suffix in ('by-hash/SHA256/'+sha, 'Packages.xz')], size, sha)
    return verify.packages(lzma.decompress(path.read_bytes()).decode('utf8'))


def folder():
    path = CACHE/datetime.now(timezone.utc).strftime('%Y%m%d-%H')
    path.mkdir(parents=True, exist_ok=True)
    check(path.resolve() == path, 'cache location')
    return path


# Keep the Independent platform out of the desktop app catalogue.
GROUPS = {
    'firefox': ('firefox',),
    # Jammy Independent desktop already supplies the other runtime libraries.
    'firefox-media': (
        'libavcodec58', 'libavutil56', 'libswresample3', 'libaom3', 'libcodec2-1.0',
        'libdav1d5', 'libgsm1', 'libshine3', 'libsnappy1v5', 'libva2', 'libva-drm2',
        'libva-x11-2', 'libvdpau1', 'libx264-163', 'libx265-199', 'libxvidcore4',
        'libzvbi0', 'libzvbi-common', 'ocl-icd-libopencl1',
    ),
    'curl': ('curl', 'libcurl4', 'libcurl3-gnutls'),
    'vim': ('vim', 'vim-common', 'vim-runtime', 'vim-tiny', 'xxd'),
    'git': ('git', 'git-man'),
    'jq': ('jq', 'libjq1', 'libonig5'),
    'geany': ('geany', 'geany-common'),
    'tmux': ('tmux', 'libutempter0'),
    **{n: (n,) for n in ('tree', 'htop', 'nano', 'unzip', 'zip', 'sqlite3', 'drawing',
                        'gnome-clocks', 'gedit', 'ripgrep', 'screen', 'less', 'wget', 'file')},
}


def names(apps):
    check(apps and all(name in GROUPS for name in apps), 'select app(s): ' + ', '.join(GROUPS))
    return sorted({p for name in apps for p in GROUPS[name]})


def record(p, origin):
    name, version, arch, path, sha = (p[s] for s in ('Package', 'Version', 'Architecture', 'Filename', 'SHA256'))
    size = int(p['Size'])
    check(name in {n for group in GROUPS.values() for n in group}
          and re.fullmatch(r'[0-9][a-zA-Z0-9+.:~-]*', version) and arch in ('arm64', 'all')
          and re.fullmatch(r'pool/[a-zA-Z0-9+._~/-]+\.deb', path) and '..' not in path
          and re.fullmatch('[a-f0-9]{64}', sha) and 0 < size < 180 << 20, 'unexpected app metadata')
    check((origin == 'mozilla') == (name == 'firefox'), 'wrong app publisher')
    return dict(version=version, arch=arch, path=path, sha=sha, size=size, origin=origin)


def catalogue(apps):
    selected = names(apps)
    found = {n: {} for n in selected}
    root = folder()

    def add(p, origin):
        name = p['Package']
        item = record(p, origin)
        previous = found[name].setdefault(item['version'], item)
        check(previous['sha'] == item['sha'], 'conflicting package version')

    if 'firefox' in selected:
        for p in mozilla(root):
            add(p, 'mozilla')
    if set(selected) - {'firefox'}:
        for suite in archive.SUITES:
            for component in ('main', 'universe'):
                for p in ubuntu(root, suite, component):
                    if p['Package'] in found and p['Package'] != 'firefox':
                        add(p, suite)
    check(all(found.values()), 'missing selected packages')
    return found


def payload(item):
    dest = CACHE/(item['sha'] + '.deb')
    hosts = [MOZILLA] if item['origin'] == 'mozilla' else archive.MIRRORS
    urls = [h + item['path'] for h in hosts]
    if item['origin'] == 'mozilla':
        download(dest, urls, item['size'], item['sha'])
    else:
        archive.fetch(dest, urls, item['size'], item['sha'])
    return dest


def send(ssh, cwd, apps, mode):
    from scripts import inspect_boot, partition_stage as stage
    check(mode in ('offline-check', 'offline-plan', 'offline-install'), 'mode')
    db = catalogue(apps)
    source = (stage.ROOT/'partition_apps.py').read_text('utf8') + '\n' + (
        stage.ROOT/'independent'/'offline_install.py').read_text('utf8')

    def invoke(statement, files=(), admin=False):
        code = (source + '\n' + statement + '\n').encode()
        compile(code, 'offline', 'exec')
        command = ('grep -qw kirin_partition /proc/cmdline && ' +
                   (inspect_boot.SUDO+'-- ' if admin else '') +
                   '/usr/bin/python3 -ISBu -c ' + shlex.quote(stage.BOOTSTRAP) + ' ' +
                   hashlib.sha256(code).hexdigest() + ' ' + str(len(code)))
        auth = b''
        if admin:
            check(sys.stdin.isatty(), 'interactive terminal required')
            auth = getpass.getpass('Independent sudo (hidden): ').encode() + b'\n'
        p = sp.run([*ssh, command], cwd=cwd, stdout=sp.PIPE,
                   input=auth + code + b''.join(f.read_bytes() for f in files))
        del auth
        if p.returncode:
            print(p.stdout.decode(errors='replace')[-1500:])
            raise SystemExit('Check package state before retrying')
        return p.stdout.decode()

    choices = {n: list(items) for n, items in db.items()}
    current = json.loads(invoke('candidates(' + repr(choices) + ')'))
    plan = {}
    for name in sorted(db):
        old, new = current[name]
        item = db[name][new]
        print(name, old or 'absent', '->', new, item['origin'], flush=True)
        if old != new:
            plan[name] = dict(item, old=old)
    if not plan or mode == 'offline-check':
        return
    check(sum(p['size'] for p in plan.values()) < 300 << 20, 'split this transaction')
    files = [payload(plan[n]) for n in sorted(plan)]
    apply = mode == 'offline-install'
    print(invoke('transaction(' + repr(plan) + ', ' + repr(apply) + ')', files, apply), flush=True)
