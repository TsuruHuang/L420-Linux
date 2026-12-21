"""Separate diagnostic overlay. Keep the deployed Jammy preview reproducible."""
from hashlib import sha256

from trial import jammy_ram_build as original
from trial.system_build import replace

FLAGS = original.FLAGS
pack = original.pack
MASKS = ('systemd-networkd.service systemd-networkd.socket systemd-networkd-wait-online.service '
         'dbus-org.freedesktop.network1.service networkd-dispatcher.service')


def parts(cfg, base):
    entry, files = original.parts(cfg, base)
    boot = files['usr/local/sbin/kirin-system'][1]
    boot = replace(boot, b'NetworkManager-wait-online.service',
                   MASKS.encode()+b' NetworkManager-wait-online.service')
    boot = replace(boot, br'LIBGL_ALWAYS_SOFTWARE=1\n',
                   br'LIBGL_ALWAYS_SOFTWARE=1\nGALLIUM_DRIVER=llvmpipe\nLP_NUM_THREADS=3\n')
    boot = replace(boot, b"        shutil.copytree('/vendor'",
                   b"        inside('/usr/bin/glib-compile-schemas','/usr/share/glib-2.0/schemas')\n"
                   b"        shutil.copytree('/vendor'")
    compile(boot, 'check-init', 'exec')
    files['usr/local/sbin/kirin-system'] = (0o600, boot)
    files['shutdown'] = (0o755, b'#!/usr/bin/python3 -ISBu\n'+boot)
    files['payload/usr/share/glib-2.0/schemas/99_kirin.gschema.override'] = (0o644, b"""[org.gnome.desktop.interface]
enable-animations=false
[org.gnome.desktop.session]
idle-delay=0
""")
    # The socket is removed by the isolated worker after success. Avoid querying
    # the vendor driver synchronously on the GTK UI thread, even on startup.
    app = files['payload/usr/local/bin/wifi'][1]
    app = replace(app, app[app.index(b'def connected()'):app.index(b'def submit(')], b'')
    app = replace(app, b'form.set_sensitive(not connected())',
                  b"form.set_sensitive(result!='Wi-Fi connected.' and sockpath.is_socket())")
    app = replace(app, b'    if automatic and connected():\n        return\n', b'')
    app = replace(app, b"'Connected to local network' if connected() else ", b'')
    app = replace(app, b'not connected() and sockpath.is_socket()', b'sockpath.is_socket()')
    app = replace(app, b'Radio service unavailable.', b'Already connected or radio unavailable.')
    compile(app, 'wifi', 'exec')
    files['payload/usr/local/bin/wifi'] = (0o755, app)
    stats = (original.HERE/'jammy_stats.py').read_bytes().replace(b'\r\n', b'\n')
    compile(stats, 'stats', 'exec')
    files['payload/usr/local/lib/kirin/stats.py'] = (0o644, stats)
    system = 'payload/etc/systemd/system/'
    files[system+'multi-user.target.d/kirin.conf'] = (0o644, b'[Unit]\nWants=kirin-stats.service\n')
    files[system+'kirin-stats.service'] = (0o644, b"""[Unit]
Description=Temporary local performance summary
ConditionKernelCommandLine=kirin_jammy_ram
[Service]
RuntimeDirectory=kirin-stats
ExecStart=/usr/bin/python3 -ISB /usr/local/lib/kirin/stats.py
Nice=10
NoNewPrivileges=yes
""")
    files['payload/usr/local/bin/kc'] = (0o755, b"""#!/bin/sh
cat /run/kirin-stats/summary
ps -C pulseaudio,systemd-networkd,gnome-shell -o comm,pcpu,rss
timeout 5 systemctl --no-pager --plain --no-legend --failed --type=service | awk '/^[a-zA-Z0-9_.-]+\\.service / {print $1}' | head -4
timeout 12 systemd-analyze blame --no-pager | grep -E ' [a-zA-Z0-9_.-]+\\.service$' | head -5
""")
    return entry, files


def signature(cfg, base):
    public = dict(cfg, data='', swap='', anchor=0, disk='', parts=[])
    return sha256(FLAGS.encode()+pack(*parts(public, base))).hexdigest()
