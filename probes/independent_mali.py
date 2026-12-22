"""Independent ARM64 offscreen probe. Stage privately and feed trusted hashes via stdin."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import types


MALI = 'libmali.so.0.23.0'
LIBS = {MALI, 'libc_secshared.so', 'libwayland-client.so.0', 'libwayland-server.so.0', 'libffi.so.6'}
MALI_PIN = '21a8a078d194d4546ac4d48d6a579fa959e702191545961eeb415ebc98bc97da'
OSAL_PIN = '5c28f5eea9e943541e87bad7af220791ab31275db8c5bda54f7ce24b53e5a4a1'
HELPER_PIN = '50dc04457469553ba96c0b365177044f1adc57750794e1b3c3a2e38194c7f87d'
MODES = ('inspect', 'compute', 'gbm')
BASE_ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
HOME = Path('/home/ubuntu')
LOCAL = Path('/usr/local/lib')


class Failure(Exception):
    pass


def need(condition, reason):
    if not condition:
        raise Failure(reason)


def guard(root):
    need(sys.platform == 'linux' and os.uname().machine == 'aarch64' and
         os.uname().release == '5.4.96-arm64-desktop' and
         os.getresuid() == (1000, 1000, 1000), 'account, architecture or kernel')
    need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, 'require -ISB')
    need(root.parent in (HOME, LOCAL) and re.fullmatch(r'\.kirin-gpu-[0-9a-f]{16}', root.name)
         and root.resolve() == root, 'workspace')
    need('kirin_partition' in Path('/proc/cmdline').read_text().split()
         and Path('/etc/kirin/partition-v1').read_bytes() == b'jammy-independent-1\n'
         and 'VERSION_ID="22.04"' in Path('/usr/lib/os-release').read_text().splitlines(),
         'wrong boot')
    for path in (Path('/'), HOME, root):
        actual = subprocess.check_output(['/usr/bin/findmnt', '-nro', 'SOURCE,FSTYPE', '-T', str(path)],
                                         stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         env=BASE_ENV, timeout=3)
        need(actual.strip() == b'/dev/sdd8 ext4', 'wrong volume')
    for path in (root, root/'lib'):
        st = path.lstat()
        access = (st.st_uid == 0 and st.st_gid == 1000 and stat.S_IMODE(st.st_mode) == 0o750
                  if root.parent == LOCAL else st.st_uid == 1000 and stat.S_IMODE(st.st_mode) == 0o700)
        need(stat.S_ISDIR(st.st_mode) and access,
             'private directory')


def regular(path, uid, limit):
    st = path.lstat()
    if LOCAL in path.parents:
        access = st.st_uid == 0 and st.st_gid == uid and stat.S_IMODE(st.st_mode) == 0o640
    else:
        access = st.st_uid == uid and stat.S_IMODE(st.st_mode) == 0o600
    need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and access and 0 < st.st_size <= limit, 'private file')


def verify_bundle(folder, hashes):
    need(isinstance(hashes, dict) and set(hashes) == LIBS and hashes[MALI] == MALI_PIN
         and hashes['libc_secshared.so'] == OSAL_PIN
         and all(isinstance(h, str) and re.fullmatch('[0-9a-f]{64}', h) for h in hashes.values()),
         'manifest')
    need({p.name for p in folder.iterdir()} == LIBS, 'library set')
    for name in sorted(LIBS):
        p = folder/name
        regular(p, 1000, 100 << 20)
        digest = hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda: f.read(1 << 20), b''):
                digest.update(block)
        need(digest.hexdigest() == hashes[name], 'library checksum')


def helper_source(path):
    source = path.read_text(encoding='utf8').encode()
    need(hashlib.sha256(source).hexdigest() == HELPER_PIN, 'helper checksum')
    return source


def devices(mode):
    if mode == 'inspect':
        return
    mali = Path('/dev/mali0')
    need(stat.S_ISCHR(mali.lstat().st_mode) and os.access(mali, os.R_OK | os.W_OK), 'Mali access')
    if mode == 'gbm':
        node = Path('/dev/dri/renderD128')
        st = node.lstat()
        need(stat.S_ISCHR(st.st_mode) and st.st_rdev == os.makedev(226, 128)
             and os.access(node, os.R_OK | os.W_OK)
             and Path('/sys/class/drm/renderD128/device').samefile('/sys/class/drm/card0/device'),
             'render node')


def check_result(mode, report):
    need(mode in MODES and isinstance(report, dict) and report.get('test') == mode
         and report.get('loaded') is True and 'error' not in report, 'invalid result')
    if mode == 'inspect':
        need(report.get('entrypoints') is True, 'missing entrypoints')
    else:
        need(report.get('mali') is True, 'wrong renderer')
        if mode == 'compute':
            need(report.get('buffer') is True, 'readback')
        else:
            need(report.get('gbm') is True and report.get('pixels') is True
                 and report.get('egl') in ([1, 4], [1, 5]), 'GBM or pixels')


def worker(root, mode, source):
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.alarm(15)
    need(os.environ.get('LD_LIBRARY_PATH') == str(root/'lib')
         and not {'DISPLAY', 'WAYLAND_DISPLAY', 'LD_PRELOAD', 'LD_AUDIT'}.intersection(os.environ),
         'worker environment')
    devices(mode)
    # Reuse only the reviewed primitives. The old CLI and its session guard stay unchanged.
    helper = types.ModuleType('offscreen_primitives')
    exec(compile(source, 'gnome_mali.py', 'exec'), vars(helper))
    try:
        helper.lib = ctypes.CDLL(str(root/'lib'/MALI), mode=os.RTLD_LOCAL | os.RTLD_NOW)
    except OSError:
        raise Failure('driver load') from None
    maps = Path('/proc/self/maps').read_text().splitlines()
    for name in LIBS:
        paths = {line.split()[-1] for line in maps if line.endswith('/' + name)}
        need(paths == {str(root/'lib'/name)}, 'unexpected library mapping')
    helper.result = {'test': mode, 'loaded': True}
    if mode == 'inspect':
        helper.result['entrypoints'] = all(hasattr(helper.lib, n) for n in
                                           ('eglInitialize', 'glClear', 'clGetPlatformIDs', 'gbm_create_device'))
    elif mode in ('compute', 'gbm'):
        try:
            getattr(helper, mode)()
        except (RuntimeError, OSError, AttributeError) as exc:
            if isinstance(exc, RuntimeError) and re.fullmatch('[A-Za-z0-9 -]{1,64}', str(exc)):
                raise Failure(str(exc)) from None
            raise Failure('driver call') from None
    check_result(mode, helper.result)
    return helper.result


def launch(script, mode, manifest):
    need(mode in MODES, 'mode')
    with tempfile.TemporaryDirectory(prefix='kirin-offscreen-', dir='/tmp') as tmp:
        env = dict(BASE_ENV, HOME=tmp, TMPDIR=tmp, XDG_CACHE_HOME=tmp, XDG_RUNTIME_DIR=tmp,
                   LD_LIBRARY_PATH=str(script.parent/'lib'))
        p = subprocess.run(['/usr/bin/python3', '-ISB', str(script), mode, '--worker'],
                           cwd=tmp, input=manifest, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=22)
    if p.returncode == -signal.SIGALRM:
        raise Failure('worker timed out')
    need(p.returncode >= 0, 'worker terminated by signal')
    need(0 < len(p.stdout) <= 1024, 'invalid worker output')
    report = json.loads(p.stdout)
    if p.returncode:
        reason = report.get('error') if isinstance(report, dict) else None
        if isinstance(reason, str) and re.fullmatch('[A-Za-z0-9 -]{1,64}', reason):
            raise Failure(reason)
        raise Failure('worker failed')
    check_result(mode, report)
    return report


def main():
    need(len(sys.argv) in (2, 3) and sys.argv[1] in MODES and sys.argv[2:] in ([], ['--worker']), 'mode')
    script = Path(__file__)
    mode = sys.argv[1]
    root = script.parent
    guard(root)
    regular(script, 1000, 65536)
    regular(root/'gnome_mali.py', 1000, 65536)
    source = helper_source(root/'gnome_mali.py')
    manifest = sys.stdin.buffer.read(1025)
    need(0 < len(manifest) <= 1024, 'manifest length')
    verify_bundle(root/'lib', json.loads(manifest))
    if sys.argv[2:]:
        return worker(root, mode, source)
    need(not any(k.startswith('LD_') for k in os.environ), 'inherited loader settings')
    return launch(script, mode, manifest)


if __name__ == '__main__':
    try:
        print(json.dumps(main()))
    except Exception as exc:
        print(json.dumps({'error': str(exc) if isinstance(exc, Failure) else type(exc).__name__}))
        sys.exit(1)
