#!/usr/bin/python3 -ISB
"""Daily user commands. Only the fixed local installation uses sudo."""
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
import sys


SOURCE = Path('/opt/kirin-codex')
LOCAL = Path('/usr/local/lib/kirin-codex')
COPY = ('/usr/bin/sudo', '--', '/usr/bin/cp', '-an', '/opt/kirin-codex', '/usr/local/lib/')
PIN = '8738f28d7737c9b49ed462dc07de238ad423191061159980af87a01abc4d5fe9'
PROGRAM = {'codex': 'bin/codex', 'rg': 'codex-path/rg'}


def require(ok, message):
    if not ok:
        sys.exit('Daily: ' + message)


def trusted(path):
    info = path.lstat()
    require(info.st_uid == 0 and not info.st_mode & 0o022 and
            (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)), 'unsafe package')
    return info


def verify(folder):
    manifest = sha256()
    trusted(folder)
    for p in sorted(folder.rglob('*'), key=lambda x: x.as_posix()):
        if stat.S_ISDIR(trusted(p).st_mode):
            continue
        h = sha256()
        with p.open('rb') as f:
            for chunk in iter(lambda: f.read(1048576), b''):
                h.update(chunk)
        manifest.update(f'{h.hexdigest()}  {p.relative_to(folder).as_posix()}\n'.encode())
    require(manifest.hexdigest() == PIN, 'incomplete or unexpected Codex package')


def prepare():
    for directory in ('/opt', '/usr', '/usr/local', '/usr/local/lib'):
        trusted(Path(directory))
    if not os.path.lexists(LOCAL):
        require(os.isatty(0) and os.isatty(2), 'first run codex --version in a local terminal')
        fs = os.statvfs(LOCAL.parent)
        require(fs.f_bavail * fs.f_frsize > 768 * 1024**2, 'insufficient RAM disk space')
        verify(SOURCE)
        print('Daily: installing the bundled Codex and rg in RAM for this boot.', file=sys.stderr)
        result = subprocess.run(COPY, cwd='/', env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
        require(result.returncode == 0, 'installation cancelled or failed')
        verify(LOCAL)
    # A previous copy might have been interrupted. Check all assets before exec.
    trusted(LOCAL)
    for src in SOURCE.rglob('*'):
        dst = LOCAL / src.relative_to(SOURCE)
        require(trusted(src).st_mode == trusted(dst).st_mode and
                (src.is_dir() or src.stat().st_size == dst.stat().st_size), 'incomplete installation')


def main(argv):
    name = Path(argv[0]).name
    require(name in PROGRAM and os.getuid() == os.geteuid() == 1000 and
            Path.home() == Path('/home/ubuntu') and
            'kirin_daily' in Path('/proc/cmdline').read_text().split(), 'wrong session')
    try:
        prepare()
    except OSError as exc:
        sys.exit('Daily: installation check failed: ' + str(exc))
    if name == 'codex':
        os.umask(0o077)
        config = os.environ.setdefault('CODEX_HOME', str(Path.home() / '.codex'))
        Path(config).mkdir(mode=0o700, exist_ok=True, parents=True)
        os.environ['PATH'] = f"{LOCAL}/bin:{LOCAL}/codex-path:" + os.environ.get('PATH', os.defpath)
    exe = str(LOCAL / PROGRAM[name])
    os.execv(exe, [exe, *argv[1:]])


if __name__ == '__main__':
    main(sys.argv)
