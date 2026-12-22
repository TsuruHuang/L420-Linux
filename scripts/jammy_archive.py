"""Windows-side Jammy mirror subset. Only trust pinned Ubuntu signatures and SHA256."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import lzma
import re
import threading
from urllib.parse import unquote

from lab.build import check
from scripts.jammy_media import ROOT, digest, verify

CACHE = ROOT/'archive'
SUITES = ('jammy', 'jammy-updates', 'jammy-security')
COMPONENTS = ('main', 'restricted', 'universe', 'multiverse')
MIRRORS = ('https://ports.ubuntu.com/ubuntu-ports/', 'https://mirrors.nju.edu.cn/ubuntu-ports/',
           'https://mirrors.huaweicloud.com/ubuntu-ports/', 'https://mirrors.cloud.tencent.com/ubuntu-ports/')
LOCAL = threading.local()
# Keep the signed lab snapshot repeatable even when the live mirrors advance.
SNAPSHOT = {
    'jammy': 'c14060cd8c6d625874dfcb9523a35a395bf4865c28b6b6a82569ef326fe92dc6',
    'jammy-updates': '9f5ff63b7718a4d69be0ac6cea5e1fc7338fc38ba21cb6367d06f22961f96eb8',
    'jammy-security': '361fc5a16370c1401ba31475f66bd617bb8f6a1b21d87d2164a6ce045c4230cf',
}


def fetch(path, urls, size=None, sha=None):
    def valid(p):
        return p.is_file() and p.stat().st_size == size and digest(p) == sha
    if path.exists():
        check(valid(path), 'invalid cached file '+path.name)
        return
    import requests
    if not hasattr(LOCAL, 'session'):
        LOCAL.session = requests.Session()
    tmp = path.with_suffix('.part')
    errors = []
    for url in urls:
        try:
            with LOCAL.session.get(url, stream=True, timeout=(8, 35)) as response:
                response.raise_for_status()
                with tmp.open('wb') as out:
                    for block in response.iter_content(262144):
                        out.write(block)
                        if out.tell() > (size or 2**20):
                            break
            if sha and not valid(tmp):
                errors.append('hash')
                continue
            tmp.replace(path)
            return
        except requests.RequestException as exc:
            errors.append(str(exc)[:80])
    raise RuntimeError((path.name, errors))


def release(suite, offline=False):
    check(suite in SUITES, 'suite')
    folder = CACHE/suite
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/'InRelease'
    if not path.exists():
        check(not offline, 'missing '+suite+'/InRelease')
        fetch(path, [m+'dists/'+suite+'/InRelease' for m in MIRRORS])
    verify.check_signature(verify.ARCHIVE, 'ubuntu-archive-keyring.gpg', path.relative_to(verify.REF).as_posix())
    s = path.read_text(encoding='utf8')
    lines = s.splitlines()
    check(all(x in lines for x in ('Origin: Ubuntu', 'Suite: '+suite, 'Codename: jammy')), suite)
    stamp, = [parsedate_to_datetime(x[6:]) for x in lines if x.startswith('Date: ')]
    age = datetime.now(timezone.utc) - stamp
    check(age >= -timedelta(minutes=15) and
          (digest(path) == SNAPSHOT[suite] or age < timedelta(days=7)), 'archive date')
    print(suite, stamp, flush=True)
    return s.split('\nSHA256:\n', 1)[1].split('\n-----', 1)[0]


def index(suite, component, hashes, offline=False):
    rel = component+'/binary-arm64/'
    name = rel+'Packages.xz'
    (sha, size, _), = [x.split() for x in hashes.splitlines() if x.endswith(' '+name)]
    check(re.fullmatch('[a-f0-9]{64}', sha), 'index hash')
    path = CACHE/suite/(component+'.xz')
    check(not offline or path.is_file(), 'missing '+str(path))
    fetch(path, [m+'dists/'+suite+'/'+suffix for m in MIRRORS
                 for suffix in (name, rel+'by-hash/SHA256/'+sha)], int(size), sha)
    return suite, component, path


def indexes(offline=False):
    with ThreadPoolExecutor(8) as pool:
        tasks = [pool.submit(index, suite, c, hashes, offline) for suite in SUITES
                 for hashes in [release(suite, offline)] for c in COMPONENTS]
        return [job.result() for job in tasks]


def requests_from_plan(log):
    check('JAMMY-PLAN' in log and 'LAB-FAILED' not in log, 'incomplete resolution')
    result = {}
    for line in log.splitlines():
        if not line.startswith("'"):
            continue
        url, name, size, tag = line.split()
        check(url.startswith("'"+MIRRORS[0]) and url.endswith("'"), 'package URL')
        rel = unquote(url[1+len(MIRRORS[0]):-1])
        check(re.fullmatch(r'pool/[\w.+~/-]+\.deb', rel) and '..' not in rel.split('/'), rel)
        check(re.fullmatch(r'[a-z0-9][a-z0-9+.-]*_[A-Za-z0-9.%+~:-]+_(arm64|all)\.deb', name)
              and ':' not in name and rel not in result, name)
        result[rel] = (name, int(size))
    check(len(result) > 0 and len(set(x[0] for x in result.values())) == len(result), 'package names')
    return result


def resolve(log):
    wanted = requests_from_plan(log)
    packages = {}
    for _, _, path in indexes():
        for entry in verify.packages(lzma.decompress(path.read_bytes()).decode()):
            rel = entry['Filename']
            if rel not in wanted:
                continue
            name, size = wanted[rel]
            sha = entry['SHA256']
            check(re.fullmatch('[a-f0-9]{64}', sha) and int(entry['Size']) == size, rel)
            expected = entry['Package']+'_'+entry['Version']+'_'+entry['Architecture']+'.deb'
            check(unquote(name) == expected, name)
            item = (size, sha, rel)
            check(packages.setdefault(name, item) == item, 'conflicting index')
    check(len(packages) == len(wanted), 'unverified dependency')
    return packages


def download(packages):
    folder = CACHE/'debs'
    folder.mkdir(exist_ok=True)
    print(len(packages), 'packages, bytes', sum(x[0] for x in packages.values()), flush=True)
    failed = []
    with ThreadPoolExecutor(12) as pool:
        tasks = [pool.submit(fetch, folder/name, [m+rel for m in MIRRORS], size, sha)
                 for name, (size, sha, rel) in sorted(packages.items(), key=lambda x: -x[1][0])]
        for i, job in enumerate(as_completed(tasks), 1):
            try:
                job.result()
            except RuntimeError as exc:
                failed.append(exc.args[0][0])
                if len(failed) <= 3:
                    print(exc, flush=True)
            if i % 100 == 0:
                print(i, 'completed, failures', len(failed), flush=True)
    check(not failed, (len(failed), failed[:10]))


if __name__ == '__main__':
    for suite, component, path in indexes():
        print(suite, component, path.stat().st_size)
