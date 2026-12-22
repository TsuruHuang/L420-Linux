"""A separate RAM-only Jammy first-service image. Never modifies a Noble input."""
import gzip
from hashlib import sha256
import io
import json
import stat
import tarfile

from lab import build
from lab.build import check
from scripts import boot_archive, jammy_media as media
from trial import l420_watch_build as watch
from trial.system_build import replace

FLAGS = replace(watch.FLAGS, 'panic=20', 'panic=0') + ' kirin_jammy'
TARGET = b'[Unit]\nDescription=Ubuntu trial\nDefaultDependencies=no\nWants=kirin-console.service\n'
UNIT = 'etc/systemd/system/kirin-console.service'
VERSIONS = {'systemd': '249.11-0ubuntu3.23', 'libc6': '2.35-0ubuntu3.19',
            'python3': '3.10.6-1~22.04.1'}
EXCLUDE = ('boot/', 'dev/', 'var/cache/', 'var/lib/cloud/', 'var/lib/apt/', 'var/lib/snapd/',
           'etc/ssh/ssh_host_', 'usr/lib/snapd/', 'usr/lib/python3/', 'usr/lib/modules/',
           'usr/share/doc/', 'usr/share/man/', 'usr/share/vim/', 'usr/share/locale/',
           'usr/share/i18n/', 'usr/share/python-babel-localedata/', 'usr/share/perl/')


def root():
    changes = {'etc/fstab': b'', 'etc/machine-id': b'', 'etc/hostname': b'kirin\n',
               'etc/cloud/cloud-init.disabled': b'', 'etc/resolv.conf': b'',
               'etc/systemd/system/kirin.target': TARGET, UNIT: b''}
    required = {'usr/bin/touch', 'usr/bin/python3', 'usr/bin/python3.10', 'usr/sbin/init',
                'usr/lib/systemd/systemd', 'usr/bin/mount', 'var/lib/dpkg/status'}
    buf = io.BytesIO()
    with tarfile.open(media.verified(media.BASE), 'r|xz') as src, tarfile.open(
            fileobj=buf, mode='w', format=tarfile.GNU_FORMAT) as dst:
        for m in src:
            path = m.name.removeprefix('./')
            check(not path.startswith('/') and '..' not in path.split('/'), 'archive path')
            if not path or path in changes or path.startswith(EXCLUDE):
                continue
            if not (m.isdir() or m.isfile() or m.issym() or m.islnk()):
                continue
            required.discard(path)
            if path == 'usr/sbin/init':
                check(m.issym() and m.linkname == '/lib/systemd/systemd', 'Jammy init link')
            body = src.extractfile(m) if m.isfile() else None
            if path == 'var/lib/dpkg/status':
                body = io.BytesIO(body.read())
                db = media.packages(body.getvalue())
                for name, version in VERSIONS.items():
                    check(db[name]['Version'] == version and db[name]['Architecture'] == 'arm64', name)
            dst.addfile(m, body)
        check(not required, 'incomplete Jammy runtime')
        for path, data in changes.items():
            m = tarfile.TarInfo(path)
            m.mode, m.size = 0o644, len(data)
            dst.addfile(m, io.BytesIO(data))
    return buf.getvalue()


def observer():
    files = boot_archive.members(watch.addon())[1]
    early = files['watch-init'][1]
    # The absolute /sbin/init symlink resolves inside Jammy only after switch_root.
    early = replace(early, b'test -x /newroot/sbin/init',
                    b'test -L /newroot/sbin/init && test -x /newroot/usr/lib/systemd/systemd || exit 4')
    early = replace(early, b' Returning to firmware.', b'')
    early = replace(early, b'    sleep 10', b"""    echo 'Jammy check stopped. Confirm before ENTER.'
    read -r answer || exit 1""")
    early = replace(early, b'grep -qw kirin_watch', b'grep -qw kirin_jammy /proc/cmdline\ngrep -qw kirin_watch')
    early = replace(early, b'Ubuntu first-service', b'Ubuntu 22.04 first-service')
    probe = files['watch.py'][1]
    probe = replace(probe, b'    tasks=[]', b"""    print('JAMMY seconds',int(time.monotonic()-start),'PID PPID NAME STATE WAIT',flush=True)
    tasks=[]""")
    probe = replace(probe, b'int(p.name),name,state', b'int(p.name),parent,name,state')
    probe = replace(probe, b"parent=='2' or state", b"parent=='2' or parent!='1' and state")
    probe = replace(probe, b'    args=Path', b'    start=time.monotonic()\n    args=Path')
    probe = replace(probe, b"{'kirin_watch',", b"{'kirin_jammy','kirin_watch',")
    compile(probe, 'watch.py', 'exec')
    return {'watch-init': early, 'watch.py': probe, 'watch.service': files['watch.service'][1]}


def image():
    # Same unpacker tools as trial.build. The switched root comes entirely from Jammy.
    pins = json.loads((build.LAB.parent/'evidence/phase2.json').read_text())['payloads']
    base = (build.CACHE/'aws.cpio').read_bytes()
    check(sha256(base).hexdigest() == pins['aws.cpio'], 'early tools')
    c = build.Cpio()
    for d in ('bin sbin lib lib/aarch64-linux-gnu usr usr/bin usr/sbin usr/lib etc dev proc sys '
              'run tmp newroot').split():
        c.add(d, mode=stat.S_IFDIR | 0o755)
    allowed = {'bin/' + n for n in 'busybox sh cat mkdir grep sleep sed dash mount tar'.split()}
    allowed.add('sbin/switch_root')
    for name, (mode, data) in boot_archive.members(base)[1].items():
        if name.startswith(('lib/', 'usr/lib/')) or name in allowed:
            c.add(name, data, mode)
    check(allowed <= c.names, 'unpacker')
    for name, data in observer().items():
        c.add(name, data)
    c.add('ubuntu.tar', root(), stat.S_IFREG | 0o600)
    c.add('TRAILER!!!', mode=0)
    blob = gzip.compress(c.raw, compresslevel=3, mtime=0)
    check(len(blob) < 220000000, 'boot attachment size')
    return blob
