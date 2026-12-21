"""Small extra initramfs. Only change the home loop detach path."""
import gzip
import io
import stat
import tarfile

from lab.build import Cpio, check
from scripts.boot_archive import members
from trial import workstation_build as w

FLAGS = w.FLAGS.replace('/station-init', '/reserve-init')
KEY = 'usr/local/sbin/kirin-home'
HOOK = b"""
            try:
                cfg = json.loads(Path('/etc/kirin/home.json').read_text())
                clean = lambda: clean_ext4(IMAGE, cfg['home'])
                if reserve_home(IMAGE, cfg['size'], clean, min(cfg['size']//16, 1024**3)):
                    print('KIRIN HOME - Reservation restored.', flush=True)
            except Exception as error:
                print('KIRIN HOME - Check reservation in UOS.',type(error).__name__,
                      str(error)[:40] if isinstance(error,ValueError) else '',flush=True)
"""


def overlay(original, inject=b''):
    archive = members(original)[1]
    with tarfile.open(fileobj=io.BytesIO(archive['system.tar'][1])) as tar:
        home = tar.extractfile(KEY).read()
        if inject:
            import json
            check(json.load(tar.extractfile('etc/kirin/home.json'))['disk']=='vda', 'simulation only')
            setup, inject = inject.split(b'###CLOSE###')
            home = w.system.replace(home,b'        self.data=check_layout(spec)',
                                    b'        self.data=check_layout(spec)'+setup)
    anchor = b"            self.loop=None\n        if HOLDER.is_mount():"
    hook = b"            self.loop=None\n"+inject+HOOK+b"        if HOLDER.is_mount():"
    home = w.system.replace(home, anchor, hook) + b'\n' + (w.HERE/'home_reserve.py').read_bytes()
    compile(home, KEY, 'exec')
    entry = w.system.replace(archive['station-init'][1], b'grep -qw kirin_station /proc/cmdline',
        b'grep -qw kirin_station /proc/cmdline\ntar --numeric-owner -xpf /reserve.tar -C /newroot')
    c = Cpio()
    c.add('reserve.tar', w.tar_bytes({KEY:(0o644,home)}),stat.S_IFREG|0o600)
    c.add('reserve-init',entry)
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(c.raw),mtime=0)
