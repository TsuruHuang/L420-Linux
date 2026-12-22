"""Independent diskless observer, no Ubuntu or UOS volumes opened."""
import gzip
from hashlib import sha256
from lab.build import Cpio
from trial import build as trial, system_build as system

FLAGS=trial.FLAGS+' kirin_watch rdinit=/watch-init'


def signature():
    return sha256(FLAGS.encode()+addon()).hexdigest()


def addon():
    early=(system.HERE/'early.sh').read_bytes().split(b'if [ "$terminal" = 1 ]')[0]
    early+=b"""grep -qw kirin_watch /proc/cmdline
cat /watch.py > /newroot/watch.py
cat /watch.service > /newroot/etc/systemd/system/kirin-console.service
echo 'KIRIN RAM - Starting Ubuntu first-service check.'
trap - EXIT
exec switch_root /newroot /usr/bin/python3 -ISBu /watch.py "$tty"
"""
    files=Cpio()
    files.add('watch-init',early)
    files.add('watch.py',(system.HERE/'l420_watch.py').read_bytes())
    files.add('watch.service',b"""[Unit]
Description=Ubuntu first service check
DefaultDependencies=no
[Service]
Type=oneshot
ExecStart=/usr/bin/touch /run/child-ok
RemainAfterExit=yes
""")
    files.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(files.raw),mtime=0)
