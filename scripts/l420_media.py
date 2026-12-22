"""One-shot, unprivileged source transfer to the existing signed-in workstation."""
import shlex
import subprocess
from scripts import noble_media as media

RECEIVE = """
import hashlib,os,sys
from pathlib import Path
folder=Path('/home/ubuntu/.kirin-noble-source')
assert os.getuid()==1000 and folder.parent.is_mount() and folder.parent.resolve()==folder.parent
assert Path('/etc/kirin/station.login').is_file() and 'kirin_station' in Path('/proc/cmdline').read_text().split()
assert os.statvfs(folder.parent).f_bavail*os.statvfs(folder.parent).f_frsize>4*1024**3
name,size,sha=sys.argv[1:]
if name=='minimal.squashfs':
    folder.mkdir(mode=0o700)
assert folder.resolve()==folder and folder.stat().st_uid==1000 and not folder.stat().st_mode & 0o077
assert name in ('minimal.squashfs','minimal.zh.squashfs')
dest=folder/name
os.umask(0o077)
with dest.open('xb') as out:
    left=int(size)
    while left:
        buf=sys.stdin.buffer.read(min(left,1024**2))
        if not buf:raise EOFError()
        out.write(buf)
        left-=len(buf)
    if sys.stdin.buffer.read(1):raise ValueError()
    out.flush()
    os.fsync(out.fileno())
with dest.open('rb') as src:
    assert hashlib.file_digest(src,'sha256').hexdigest()==sha
os.fsync(os.open(folder,os.O_DIRECTORY))
print('KIRIN-MEDIA-OK')
"""


def stage(ssh, tmp):
    media.signed()
    for name in media.LAYERS:
        media.verify(name, media.CACHE/name)
    for name, (_, size, sha) in media.LAYERS.items():
        remote = 'python3 -ISB -c ' + shlex.quote(RECEIVE) + f' {name} {size} {sha}'
        with (media.CACHE/name).open('rb') as src:
            result = subprocess.run([*ssh, remote], cwd=tmp, stdin=src, capture_output=True, timeout=1800)
        if result.returncode or result.stdout.strip()!=b'KIRIN-MEDIA-OK':
            raise RuntimeError('Check remote state before continuing: '+name)
        print('Verified', name, size, flush=True)
