"""Combine the ordinary Jammy login and vendor radio with an immutable desktop."""
from functools import lru_cache
import gzip
from hashlib import sha256
import stat

from lab.build import Cpio, check
from scripts import toolkit
from trial import jammy_disk_build as old
from trial.system_build import replace

FLAGS = old.FLAGS + ' kirin_daily'
KEY = old.KEY
HOME_UNIT = b"""[Unit]
Description=Close the Kirin personal directory after user sessions
ConditionKernelCommandLine=kirin_daily
DefaultDependencies=no
After=local-fs.target home-ubuntu.mount
Before=systemd-user-sessions.service display-manager.service user@1000.service shutdown.target umount.target
Conflicts=shutdown.target umount.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/mountpoint -q /home/ubuntu
ExecStop=/usr/bin/python3 -ISBu /usr/local/lib/kirin/close-home
StandardOutput=journal+console
TimeoutStopSec=60
"""
STOP = b"""import json,os,runpy,subprocess,time
from pathlib import Path
base = Path('/run/initramfs')
cfg = json.loads((base/'etc/kirin/preview.json').read_bytes())
guard = runpy.run_path(str(base/'layout.py'))
home = Path('/home/ubuntu')
if os.getuid() or 'kirin_daily' not in Path('/proc/cmdline').read_text().split():
    raise SystemExit(1)
device = '/dev/'+cfg['disk']+'5'
os.sync()
for attempt in range(20):
    if not home.is_mount():
        break
    guard['require'](guard['command']('findmnt','-nro','SOURCE','-M',str(home)) ==
                     device+'[/root/.kirin-jammy-home-v1/ubuntu]', 'home mapping')
    if subprocess.run(['umount',str(home)],capture_output=True,timeout=10).returncode == 0:
        break
    time.sleep(1)
os.sync()
guard['require'](not home.is_mount() and guard['check_layout'](cfg)==Path(device), 'home still busy')
print('KIRIN - Home safely closed.', flush=True)
"""


def parts(cfg, base):
    entry, files = old.parts(dict(cfg, volume='', capacity=0), base)
    entry = replace(entry, b'    trap - EXIT', b"""    grep -qw kirin_daily /proc/cmdline
    mkdir -p /newroot/payload/opt/kirin-codex
    /bin/busybox gzip -dc /kirin-codex.tgz | tar --no-same-owner -xf - -C /newroot/payload/opt/kirin-codex
    test -x /newroot/payload/opt/kirin-codex/bin/codex
    trap - EXIT""")
    src = files[KEY][1]
    boot = src[:src.index(b'def detach(')] + src[src.index(b'def enter():'):src.index(b'"""Persistent Jammy')]
    boot += src[src.index(b'def report('):src.index(b'if __name__')]
    boot = replace(boot,b'def configure(password):',b'def configure(password, encrypted):')
    boot = replace(boot,b"'/usr/sbin/chpasswd']",b"'/usr/sbin/chpasswd',*(['-e'] if encrypted else [])]")
    boot += (old.ram.HERE/'jammy_daily.py').read_bytes().replace(b'\r\n',b'\n')
    compile(boot, KEY, 'exec')
    files[KEY] = (0o600,boot)
    del files['shutdown']
    # All server and client code for Wi-Fi stays identical except the root type check.
    lease = 'payload/usr/local/lib/kirin/lease'
    files[lease] = (0o755, replace(files[lease][1], b"['/','ext4']", b"['/','overlay']"))
    files['payload/usr/local/lib/kirin/close-home'] = (0o755,STOP)
    compile(STOP, 'close-home', 'exec')
    system = 'payload/etc/systemd/system/'
    files[system+'kirin-home.service'] = (0o644,HOME_UNIT)
    files[system+'multi-user.target.d/kirin-home.conf'] = (0o644,b'[Unit]\nWants=kirin-home.service\n')
    files['payload/usr/local/bin/codex'] = (0o755,b"""#!/bin/sh
export PATH="/opt/kirin-codex/bin:/opt/kirin-codex/codex-path:$PATH"
exec /opt/kirin-codex/bin/codex "$@"
""")
    return entry, files


@lru_cache(maxsize=1)
def tools_layer():
    raw = (toolkit.CACHE/'codex.tgz').read_bytes()
    check(sha256(raw).hexdigest() == toolkit.CODEX_SHA, 'Codex archive')
    cpio = Cpio()
    cpio.add('kirin-codex.tgz', raw, stat.S_IFREG|0o600)
    cpio.add('TRAILER!!!', mode=0)
    return gzip.compress(bytes(cpio.raw), compresslevel=0, mtime=0)


def pack(entry, files):
    return tools_layer() + old.pack(entry, files)


def signature(cfg, base):
    public = dict(cfg, data='', swap='', anchor=0, disk='', parts=[])
    return sha256(FLAGS.encode()+tools_layer()+old.pack(*parts(public,base))).hexdigest()
