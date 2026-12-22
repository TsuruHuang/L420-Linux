"""On Windows, stage verified Ubuntu ARM64 networking tools for offline transfer."""
import argparse
import json
import lzma
import re
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from scripts import verify_inputs as v
from trial.build import source, SHA

CACHE = v.REF / 'offline-net'
PACKAGES = ('iw', 'rfkill', 'wireless-regdb', 'wpasupplicant', 'libnl-3-200',
            'libnl-genl-3-200', 'libnl-route-3-200', 'libpcsclite1')
URL = 'https://ports.ubuntu.com/ubuntu-ports/'


def inputs(packages=PACKAGES):
    pinned = json.loads((v.REF.parent / 'evidence/inputs.json').read_text(encoding='utf8'))
    selected = {}
    for suite in ('noble', 'noble-updates'):
        v.check_signature(v.ARCHIVE, 'ubuntu-archive-keyring.gpg', suite + '.release')
        release = (v.REF/(suite+'.release')).read_text(encoding='utf8').splitlines()
        data = (v.REF/(suite+'.xz')).read_bytes()
        digest = sha256(data).hexdigest()
        row = [digest, str(len(data)), 'main/binary-arm64/Packages.xz']
        v.require('Suite: ' + suite in release and digest == pinned[suite]['index_sha256']
                  and any(line.split() == row for line in release), 'index mismatch')
        for p in v.packages(lzma.decompress(data).decode()):
            if p['Package'] not in packages:
                continue
            v.require(p['Architecture'] in ('arm64', 'all') and '..' not in p['Filename'] and
                      re.fullmatch(r'pool/main/[-A-Za-z0-9_./+~]+\.deb',p['Filename']), 'unexpected package')
            selected[p['Package']] = dict(suite=suite, **{k:p[k] for k in
                                          ('Architecture','Version','SHA256','Size','Filename')})
    v.require(set(selected) == set(packages), 'incomplete selection')
    return selected


def server():
    with source() as archive:
        status = v.archive_member(archive, '/var/lib/dpkg/status').decode()
        db = {m['Package']:m['Version'] for m in v.packages(status)
              if m.get('Status') == 'install ok installed'}
        names = {m.name.removeprefix('./') for m in archive if m.isfile()}
    v.require({'usr/sbin/sshd','usr/bin/ssh-keygen','usr/lib/openssh/sftp-server'} <= names,
              'missing SSH binaries')
    return {p:db[p] for p in ('openssh-client','openssh-server','openssh-sftp-server')}


def verify(path, rec):
    v.require(path.is_file() and path.stat().st_size == int(rec['Size']) and
              sha256(path.read_bytes()).hexdigest() == rec['SHA256'], f'bad package: {path.name}')


def stage(fetch=False):
    services = server()
    print('Image has', services, flush=True)
    records = inputs()
    CACHE.mkdir(exist_ok=True)
    for name, record in sorted(records.items()):
        path = CACHE / Path(record['Filename']).name
        if not path.is_file() and fetch:
            with tempfile.TemporaryDirectory(dir=CACHE) as d:
                tmp = Path(d)/path.name
                subprocess.run(['curl.exe', '-q', '-fsSL', '--proto', '=https', '--proto-redir', '=https',
                                '--connect-timeout','12','--max-time','90','--retry','2',
                                '-o',str(tmp), URL + record['Filename']], check=True, timeout=300)
                verify(tmp, record)
                tmp.replace(path)
        verify(path, record)
        print('OK', name, record['Version'], flush=True)
    manifest = dict(source=URL, root_sha256=SHA, ssh=services, packages=records)
    (CACHE/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf8', newline='\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch',action='store_true',help='Windows only: download missing files')
    stage(parser.parse_args().fetch)
