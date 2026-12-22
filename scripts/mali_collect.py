"""Copy four factory userspace libraries over ordinary UOS SSH. No system changes."""
import getpass
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import re
import shlex
import sys
import tarfile

from scripts import inspect_boot, verify_inputs as v

CACHE = v.REF/'gui-lab'/'mali'
LIB = '/usr/lib/aarch64-linux-gnu/'
FILES = {'libmali.so.0.23.0': LIB+'libmali.so.0.23.0', 'libc_secshared.so': '/usr/lib/libc_secshared.so',
         'libwayland-client.so.0': LIB+'libwayland-client.so.0', 'libwayland-server.so.0': LIB+'libwayland-server.so.0'}
PRIVATE = {'wl_proxy_ref', 'wl_proxy_unref', 'wl_proxy_get_refcount'}
REMOTE = """import hashlib, io, os, subprocess, sys, tarfile
from pathlib import Path
def output(*args):
    return subprocess.check_output(args).decode().strip()

if (os.getuid() == 0 or os.uname().release != '5.4.96-arm64-desktop' or
    output('findmnt', '-nro', 'SOURCE', '/') != '/dev/sdd3' or
    'ID=uos' not in Path('/etc/os-release').read_text().replace('"','').splitlines()):
    sys.exit(1)
data = {}
for name, path in FILES.items():
    file = Path(path).resolve()
    if str(file.parent) not in ('/usr/lib','/usr/lib/aarch64-linux-gnu') or not file.is_file():
        sys.exit(2)
    if file.stat().st_uid or file.stat().st_size > 100*1024*1024:
        sys.exit(3)
    if name.startswith('libwayland-'):
        package = name.split('.')[0]+'0'
        if str(file) not in output('dpkg-query','-L',package).splitlines():
            sys.exit(4)
        if output('dpkg','-V',package).strip():
            sys.exit(5)
    data[name] = file.read_bytes()
with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as archive:
    for name, content in sorted(data.items()):
        entry = tarfile.TarInfo(name)
        entry.size = len(content)
        archive.addfile(entry, io.BytesIO(content))
"""


def checked(raw):
    v.require(0 < len(raw) < 140*1024**2, 'archive size')
    result = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        for item in archive:
            v.require(item.name in FILES and item.name not in result and item.isfile(), 'unexpected file')
            result[item.name] = archive.extractfile(item).read()
    v.require(result.keys() == FILES.keys(), 'incomplete archive')
    pins = json.loads((v.REF.parent/'evidence/target.json').read_text())['vendor_sha256']
    for name, data in result.items():
        if not name.startswith('libwayland-'):
            v.require(hashlib.sha256(data).hexdigest() == pins[FILES[name]], 'factory hash mismatch')
        symbols = v.exports(data)
        if name == 'libwayland-client.so.0':
            v.require(PRIVATE <= symbols, 'missing factory interfaces')
        if name.startswith('libmali'):
            v.require({'eglInitialize','eglGetDisplay','eglGetProcAddress'} <= symbols, 'missing EGL')
    return result


def collect(run):
    source = 'FILES = '+repr(FILES)+'\n'+REMOTE
    raw = run('LC_ALL=C /usr/bin/python3 -ISB -c '+shlex.quote(source))
    files = checked(raw)
    digest = hashlib.sha256(raw).hexdigest()
    CACHE.mkdir(exist_ok=True, parents=True)
    dest = v.REF/'network'/'gnome-work'/('mali-'+digest[:12]+'.tar')
    if not dest.exists():
        with dest.open('xb') as f:
            f.write(raw)
    v.require(dest.read_bytes() == raw, 'cache changed')
    print('Verified factory files',len(files), 'bytes',len(raw), dest.name, digest)


def trial_bundle():
    """Rebuild an isolated runtime. Never unpack the full archive into Ubuntu."""
    work = v.REF/'network'/'gnome-work'
    original = (work/'mali-ab014ebd35fe.tar').read_bytes()
    files = checked(original)
    with tarfile.open(CACHE/'companions.tar', mode='r:') as archive:
        libs = json.load(archive.extractfile('manifest.json'))['libraries']
        for name, value in files.items():
            key = 'libmali.so.0' if name.startswith('libmali') else name
            v.require(hashlib.sha256(value).hexdigest() == libs[key][1], 'different library sets')
        name = 'libffi.so.6'
        value = archive.extractfile(libs[name][1]).read()
        v.require(hashlib.sha256(value).hexdigest() == libs[name][1] and
                  'ffi_call' in v.exports(value), 'invalid libffi')
        files[name] = value
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode='w') as bundle:
        for name, value in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(value)
            info.mode = 0o600
            bundle.addfile(info, io.BytesIO(value))
    sha = hashlib.sha256(raw.getvalue()).hexdigest()
    path = work/('gpu-'+sha[:12]+'.tar')
    if not path.exists():
        with path.open('xb') as target:
            target.write(raw.getvalue())
    v.require(path.read_bytes() == raw.getvalue(), 'invalid GPU cache')
    print(path.name, sha)


def companions(run):
    from probes.mali_companions import NAMES, PIN
    source = (v.REF.parent/'probes/mali_companions.py').read_text(encoding='utf8')
    raw = run('LC_ALL=C /usr/bin/python3 -ISB -c '+shlex.quote(source))
    v.require(len(raw) < 170*1024**2, 'inventory size')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        meta = json.load(archive.extractfile('manifest.json'))
        v.require(set(meta['libraries']) <= set(NAMES) and
                  meta['libraries']['libmali.so.0'][1] == PIN, 'driver manifest')
        for item in archive:
            if item.name == 'manifest.json':
                continue
            v.require(item.isfile() and meta['objects'][item.name] == item.size and
                      hashlib.sha256(archive.extractfile(item).read()).hexdigest() == item.name,
                      'driver transfer mismatch')
        v.require(set(archive.getnames()) == set(meta['objects']) | {'manifest.json'}, 'missing blob')
    CACHE.mkdir(exist_ok=True, parents=True)
    dest = CACHE/'companions.tar'
    if not dest.exists():
        with dest.open('xb') as f:
            f.write(raw)
    v.require(dest.read_bytes() == raw, 'existing cache differs')
    print('Verified archive',len(meta['libraries']),'libraries,',len(meta['support']),'package files')


if __name__ == '__main__':
    if (not sys.stdin.isatty() or len(sys.argv) < 2 or sys.argv[2:] not in ([], ['--companions'])
            or not re.fullmatch(r'[\w][\w.-]*@[0-9.]+',sys.argv[1])
            or not ipaddress.IPv4Address(sys.argv[1].split('@')[1]).is_private):
        raise SystemExit('known local UOS user@address and terminal required')
    (companions if sys.argv[2:] else collect)(
        inspect_boot.command_runner(sys.argv[1], getpass.getpass('UOS SSH (hidden): ')))
