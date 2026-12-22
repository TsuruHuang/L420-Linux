"""Offline RAM desktop inputs. Downloads only on Windows, from signed Ubuntu ARM64 indexes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import lzma
from pathlib import Path
import re
import subprocess as sp
import tempfile

from scripts import offline_net as net, verify_inputs as v
from scripts.collect import digest

CACHE = v.REF/'desktop-lab'
UNIVERSE = {'noble': '6df230cf5cfebcbd59e4e2713b8eed07dc0aaed66fb471ebf046cb70ccb07275',
            'noble-updates': '86aa5b483f99a75ef4dfe34e616b7a8ba3eb7a44ace42748d1bc9adbed8e975b'}
PACKAGES = """jwm xterm xbitmaps libutempter0 libxft2 libfontconfig1 fontconfig-config fontconfig
fonts-wqy-microhei fonts-dejavu-mono fonts-dejavu-core python3-tk blt tk8.6-blt2.5 libtk8.6 libtcl8.6 libxss1
libcairo2 libcairo-gobject2 libjpeg8 libjpeg-turbo8 libpango-1.0-0 libpangoft2-1.0-0 libpangoxft-1.0-0
libpangocairo-1.0-0 libfribidi0 libthai0 libthai-data libdatrie1 libharfbuzz0b libgraphite2-3
libxcb-render0 libxcb-shm0 librsvg2-2 libgdk-pixbuf-2.0-0 libgdk-pixbuf2.0-common libtiff6
libdeflate0 libjbig0 liblerc4 libwebp7 libxml2 libicu74""".split()


def obtain(path, filename, expected, fetch):
    if fetch and not path.exists():
        with tempfile.TemporaryDirectory(dir=CACHE) as d:
            tmp = Path(d)/path.name
            sp.run(['curl.exe', '-q', '-fsSL', '--proto', '=https', '--proto-redir', '=https',
                    '--connect-timeout', '10', '--retry', '2', '--retry-all-errors', '--max-time', '90',
                    '-o', tmp, net.URL+filename], check=True, timeout=290)
            v.require(digest(tmp.read_bytes()) == expected, 'download hash '+path.name)
            tmp.replace(path)
    v.require(digest(path.read_bytes()) == expected, 'cache hash '+path.name)


def stage(fetch=False):
    CACHE.mkdir(exist_ok=True)
    records = {}
    pinned = json.loads((v.REF.parent/'evidence/inputs.json').read_text(encoding='utf8'))
    for suite, expected in UNIVERSE.items():
        v.check_signature(v.ARCHIVE, 'ubuntu-archive-keyring.gpg', suite+'.release')
        release = (v.REF/(suite+'.release')).read_text(encoding='utf8').splitlines()
        v.require('Suite: '+suite in release, 'suite')
        for section in ('main', 'universe'):
            name = section+'/binary-arm64/Packages.xz'
            if section == 'universe':
                path = CACHE/('universe.xz' if suite == 'noble' else 'universe-updates.xz')
                obtain(path, 'dists/'+suite+'/'+name, expected, fetch)
                sha = expected
            else:
                path = v.REF/(suite+'.xz')
                sha = pinned[suite]['index_sha256']
            raw = path.read_bytes()
            v.require(digest(raw) == sha and any(line.split() == [sha, str(len(raw)), name]
                                                  for line in release), 'index '+name)
            for item in v.packages(lzma.decompress(raw).decode()):
                package = item['Package']
                if package not in PACKAGES:
                    continue
                v.require(item['Architecture'] in ('arm64', 'all') and '..' not in item['Filename'] and
                          re.fullmatch(r'pool/(main|universe)/[-A-Za-z0-9_./+~]+\.deb', item['Filename']),
                          'package path')
                records[package] = dict(suite=suite, **{k:item[k] for k in
                                          ('Architecture','Version','SHA256','Size','Filename')})
    v.require(set(records) == set(PACKAGES), 'missing '+str(set(PACKAGES)-records.keys()))

    def get(item):
        path = CACHE/Path(item['Filename']).name
        obtain(path, item['Filename'], item['SHA256'], fetch)
        net.verify(path, item)
        return int(item['Size'])

    with ThreadPoolExecutor(max_workers=5) as pool:
        total = sum(pool.map(get, records.values()))
    print(len(records), 'verified desktop packages, bytes', total, flush=True)
    (CACHE/'manifest.json').write_text(json.dumps(records, sort_keys=True, indent=2)+'\n', newline='\n')
    return records


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    stage(parser.parse_args().fetch)
