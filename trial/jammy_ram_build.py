"""A separate RAM preview for L420. No writable disk or installer paths."""
import gzip
import json
import stat
from hashlib import sha256

from lab.build import Cpio, check
from trial import l420_build as native
from trial.system_build import replace

HERE = native.HERE
FLAGS = (native.FLAGS.replace('kirin_system kirin_noble', 'kirin_jammy_ram')
         .replace('panic=20','panic=0').replace('rdinit=/noble-init','rdinit=/jammy-ram-init'))
KEYS = ('disk','parts','data','swap','anchor','bytes','sha256')


def parts(cfg, base):
    if base is None:
        # Factory media supplies a fresh network.tar, without the historical workstation.
        entry = (HERE/'early.sh').read_bytes().replace(b'\r\n', b'\n')
        entry = replace(entry,b'Starting Ubuntu in RAM',b'Preparing Ubuntu System')
        entry = replace(entry,b'test -x /newroot/sbin/init',
                        b'tar --numeric-owner -xpf /network.tar -C /newroot\n'
                        b'tar --numeric-owner -xpf /system.tar -C /newroot\n'
                        b'test -x /newroot/sbin/init')
        entry = replace(entry,b'/usr/local/sbin/kirin-init',b'/usr/local/sbin/kirin-system')
    else:
        entry, _ = native.core({},base)
    entry = replace(entry,b'    sleep 10\n    /bin/busybox reboot -f',
                    b"    echo 'Confirm before ENTER to restart.'\n    read -r reply || exit 1\n    /bin/busybox reboot -f")
    entry = replace(entry,b' Returning to firmware.',b'')
    entry = replace(entry,b'Preparing Ubuntu System',b'Ubuntu 22.04 RAM preview')
    entry = replace(entry,b'    trap - EXIT',b'    grep -qw kirin_jammy_ram /proc/cmdline\n    trap - EXIT')
    layout = (HERE/'home_volume.py').read_bytes()
    layout = (layout.split(b'ROOT = Path(')[0] +
              layout[layout.index(b'def require('):layout.index(b'def check_image(')] +
              layout[layout.index(b'def check_layout('):layout.index(b'class Volume:')])
    boot = (HERE/'jammy_ram.py').read_bytes().replace(b'\r\n',b'\n')
    assets = {}
    native.support(assets)
    wifi = assets['payload/usr/local/bin/wifi'][1]
    wifi = replace(wifi,b'kirin_noble',b'kirin_jammy_ram')
    wifi = replace(wifi,b"remember = Gtk.CheckButton(label='Remember in Ubuntu login keyring',active=True)",
                   b"remember = Gtk.CheckButton(label='RAM preview - no saved credentials',active=False)\n    remember.set_sensitive(False)")
    wifi = replace(wifi,b'    box.add(forget)',b'    # No stored networks in a disposable session.')
    files = {name:assets[name] for name in ('radio.py','payload/etc/X11/xorg.conf.d/20-l420.conf',
                                             'payload/usr/share/applications/kirin-wifi.desktop')}
    files.update({
        'payload/usr/local/bin/wifi':(0o755,wifi),
        'etc/kirin/preview.json':(0o600,json.dumps({k:cfg[k] for k in KEYS},sort_keys=True).encode()),
        'layout.py':(0o600,layout),
        'usr/local/sbin/kirin-system':(0o600,boot),
        'shutdown':(0o755,b'#!/usr/bin/python3 -ISBu\n'+boot),
    })
    for name in ('layout.py','usr/local/sbin/kirin-system','shutdown','radio.py','payload/usr/local/bin/wifi'):
        compile(files[name][1],name,'exec')
    return entry,files


def pack(entry,files):
    c = Cpio()
    c.add('system.tar',native.w.tar_bytes(files),stat.S_IFREG|0o600)
    c.add('jammy-ram-init',entry)
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(c.raw),mtime=0)


def signature(cfg,base):
    public = dict(cfg, data='',swap='',anchor=0,disk='',parts=[])
    return sha256(FLAGS.encode()+pack(*parts(public,base))).hexdigest()
