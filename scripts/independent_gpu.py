"""Stage the previously pinned factory bundle for one ordinary-user offscreen test."""
import getpass
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile

from lab.build import check
from probes import independent_mali as probe
from scripts.collect import digest
from scripts.inspect_boot import SUDO
from scripts.partition_stage import BOOTSTRAP

HERE = Path(__file__).resolve().parents[1]

REMOTE = """
import json, os, pwd, secrets, subprocess
from pathlib import Path
home = Path('/home/ubuntu')
dest = Path('/usr/local/lib')
account = pwd.getpwnam('ubuntu')
if (os.getresuid() != (0,)*3 or (account.pw_uid,account.pw_gid)!=(1000,1000) or home.resolve() != home or
    dest.resolve()!=dest or any(p.stat().st_uid or p.stat().st_mode & 0o022 for p in (dest,*dest.parents)) or
    'kirin_partition' not in Path('/proc/cmdline').read_text().split() or
    Path('/etc/kirin/partition-v1').read_bytes() != b'jammy-independent-1\\n' or
    any(subprocess.check_output(['/usr/bin/findmnt','-nro','SOURCE,FSTYPE','-T',str(p)],
        stdin=subprocess.DEVNULL,timeout=4).strip()!=b'/dev/sdd8 ext4' for p in ('/',home,dest))):
    raise SystemExit('wrong target')
os.umask(0o077)
root = dest / ('.kirin-gpu-' + secrets.token_hex(8))
root.mkdir(mode=0o700)
created = []
try:
    (root/'lib').mkdir(mode=0o700)
    for directory in (root,root/'lib'):
        os.chown(directory,0,1000)
        directory.chmod(0o750)
    hashes = {}
    for name, size, sha in entries:
        data = sys.stdin.buffer.read(size)
        if len(data)!=size or hashlib.sha256(data).hexdigest()!=sha:
            raise SystemExit('transfer incomplete')
        path = root / name
        if path.parent not in (root,root/'lib') or '..' in path.parts:
            raise SystemExit('unsafe path')
        with path.open('xb') as f:
            created.append(path)
            f.write(data)
        del data
        os.chown(path,0,1000)
        path.chmod(0o640)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=sha:
            raise SystemExit('readback failed')
        if path.parent==root/'lib':
            hashes[path.name] = sha
    if sys.stdin.buffer.read(1):
        raise SystemExit('extra payload')
    for mode in modes:
        p = subprocess.run(['/usr/bin/python3','-ISB',str(root/'independent_mali.py'),mode],
                           user=1000,group=1000,extra_groups=os.getgrouplist('ubuntu',1000),cwd='/',
                           input=json.dumps(hashes).encode(), env={'PATH':'/usr/bin:/bin','LC_ALL':'C'},
                           timeout=30, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if len(p.stdout)>1024:
            raise SystemExit('invalid probe response')
        print(p.stdout.decode().strip(), flush=True)
        if p.returncode:
            raise SystemExit(1)
finally:
    for p in created:
        p.unlink()
    (root/'lib').rmdir()
    root.rmdir()
"""


def payload():
    pin = json.loads((HERE/'evidence/gui-trials.json').read_text('utf8'))['second_boot']['mali']['trial_tar_sha256']
    path = HERE/'references/network/gnome-work'/('gpu-' + pin[:12] + '.tar')
    check(path.resolve() == path and path.stat().st_size < 140 << 20, 'private bundle')
    raw = path.read_bytes()
    check(digest(raw) == pin, 'wrong vendor archive')
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        for entry in archive:
            check(entry.isfile() and entry.name in probe.LIBS and 'lib/'+entry.name not in files,
                  'unexpected library')
            files['lib/'+entry.name] = archive.extractfile(entry).read()
    check(len(files) == len(probe.LIBS), 'incomplete bundle')
    files['gnome_mali.py'] = probe.helper_source(HERE/'probes/gnome_mali.py')
    files['independent_mali.py'] = (HERE/'probes/independent_mali.py').read_text('utf8').encode()
    entries = [(k, len(v), digest(v)) for k, v in files.items()]
    code = ('entries=' + repr(entries) + '\nmodes=' + repr(probe.MODES) + '\n' + REMOTE).encode()
    compile(code, 'gpu-stage', 'exec')
    return code, b''.join(files.values())


def run(ssh, cwd):
    check(sys.stdin.isatty(), 'interactive terminal required')
    code, data = payload()
    cmd = ('grep -qw kirin_partition /proc/cmdline && ' + SUDO + '-- /usr/bin/python3 -ISBu -c ' +
           shlex.quote(BOOTSTRAP) + ' ' + digest(code) + ' ' + str(len(code)))
    auth = getpass.getpass('Independent staging sudo (hidden): ').encode() + b'\n'
    result = subprocess.run([*ssh, cmd], input=auth+code+data, cwd=cwd, stdout=subprocess.PIPE, timeout=180)
    del auth
    reports = result.stdout.splitlines()
    for mode, line in zip(probe.MODES, reports):
        report = json.loads(line)
        print(mode, report)
        probe.check_result(mode, report)
    check(len(reports) == len(probe.MODES) and result.returncode == 0, 'incomplete probe or cleanup')
