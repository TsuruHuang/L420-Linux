"""Recreate four offline trials on a new RAM boot without installing Debian hooks."""
import hashlib
import os
from pathlib import Path
import subprocess as sp
import sys
import tarfile

GUI = 'ef74574cd2bdf91e3599012ded52d35d2a2fd71f8c5ea1987d4d3bc543f093f9'
CHAT = '8bc0ba9be59676b2393be3ab9261e293a1af63976dbaca3a4d00d9a930133ba1'
HOME = Path('/home/ubuntu')


def digest(parts):
    sha = hashlib.sha256()
    for part in parts:
        if not part.is_file() or part.is_symlink():
            raise ValueError('invalid input')
        with part.open('rb') as f:
            for chunk in iter(lambda: f.read(1024**2), b''):
                sha.update(chunk)
    return sha.hexdigest()


def setup(launcher):
    check = sp.check_output
    if (os.getuid() != 1000 or HOME != Path.home() or
            'kirin_gnome' not in Path('/proc/cmdline').read_text().split() or
            check(['findmnt','-nro','FSTYPE','/']).strip() != b'tmpfs' or
            check(['findmnt','-nro','FSTYPE','-T','/dev/shm']).strip() != b'devtmpfs'):
        raise SystemExit('only GNOME RAM')
    chat = Path('/dev/shm')/('kirin-'+CHAT[:12])
    bundle = HOME/('gui-'+GUI[:12]+'.tar')
    parts = [HOME/f'chat-{CHAT[:12]}-{i:02d}.part' for i in range(8)]
    folder = HOME/'kirin-apps'
    if (folder.exists() or chat.exists() or launcher.parent != HOME or
            launcher.name != 'apps-'+digest([launcher])[:12]+'.py' or
            digest([bundle]) != GUI or digest(parts) != CHAT):
        raise SystemExit('unexpected trial state')
    os.umask(0o077)
    folder.mkdir()
    (folder/'packages').mkdir()
    (folder/'runtime').mkdir()
    with tarfile.open(bundle, 'r:') as archive:
        for item in archive:
            if not item.isfile() or '/' in item.name or not item.name.endswith('.deb'):
                raise ValueError('unexpected archive member')
            file = folder/'packages'/item.name
            with file.open('xb') as f:
                f.write(archive.extractfile(item).read())
            sp.run(['dpkg-deb', '-x', file, folder/'runtime'], check=True)
    sp.run(['glib-compile-schemas',folder/'runtime/usr/share/glib-2.0/schemas'], check=True)
    chat.mkdir()
    with sp.Popen(['cat', *parts], stdout=sp.PIPE) as src:
        sp.run(['dpkg-deb','-x','-',chat], stdin=src.stdout, check=True)
        if src.wait():
            raise SystemExit('incomplete transfer')
    for name in ('calc','edit','fonts','chat'):
        sp.run(['/usr/bin/python3','-ISB',launcher,'publish',name], check=True)
    print('Four RAM shortcuts ready')


if __name__ == '__main__':
    setup(Path(sys.argv[1]))
