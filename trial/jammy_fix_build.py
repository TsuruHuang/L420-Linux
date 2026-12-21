"""Independent RAM overlay. Keep both previous Jammy boot archives reproducible."""
from hashlib import sha256

from trial import jammy_check_build as previous
from trial.system_build import replace

FLAGS, pack = previous.FLAGS, previous.pack
HERE = previous.original.HERE

CONSOLE = b"""
def reset_console():
    # The display manager may have left the active VT in graphics/keycode mode.
    import termios
    with open('/dev/tty1','r+b',buffering=0) as console:
        fd = console.fileno()
        for request, value in ((0x5606, 1), (0x4B3A, 0), (0x4B45, 3)):
            fcntl.ioctl(fd, request, value)  # VT_ACTIVATE, KD_TEXT, K_UNICODE
        attrs = termios.tcgetattr(fd)
        attrs[0] = termios.ICRNL
        attrs[1] = termios.OPOST | termios.ONLCR
        attrs[3] = termios.ICANON | termios.ECHO
        termios.tcsetattr(fd, termios.TCSAFLUSH, attrs)
        console.write(b'\\nKIRIN - Closing RAM desktop. Please wait.\\n')
        if 'console=ttyAMA0' not in args:
            os.dup2(fd,1)
            os.dup2(fd,2)
"""


def radio_source(source):
    # Keep the same platform initialization and protected, UID-gated socket.
    source = source[:source.index(b'        while True:\n            client,_ = server.accept()')]
    source = source[:source.index(b'def address(')] + source[source.index(b'def radio('):]
    return (source+b'        accept_requests(server)\n\n' +
            (HERE/'jammy_radio.py').read_bytes().replace(b'\r\n', b'\n'))


def parts(cfg, base):
    entry, files = previous.parts(cfg, base)

    def update(name, body):
        compile(body, name, 'exec')
        files[name] = (files[name][0], body)

    shutdown = files['shutdown'][1]
    shutdown = replace(shutdown, b"if __name__ == '__main__':", CONSOLE+b"\nif __name__ == '__main__':")
    shutdown = replace(shutdown, b"            check(cmd('findmnt','-nro','FSTYPE','-M','/oldroot')",
                       b"""            use_vt = False
            try:
                reset_console()
                use_vt = True
            except OSError:
                print('KIRIN - Console reset unavailable.',flush=True)
            check(cmd('findmnt','-nro','FSTYPE','-M','/oldroot')""")
    shutdown = replace(shutdown, b"                libc.reboot(0x4321fedc)",
                       b"""                print('KIRIN - Powering off.',flush=True)
                libc.reboot(0x4321fedc)""")
    shutdown = replace(shutdown, b"    print('KIRIN RAM ONLY. Confirm before ENTER to restart.',flush=True)\n"
                       b"    tty = 'ttyAMA0' if 'console=ttyAMA0' in args else 'tty1'",
                       b"""    import termios
    tty = 'tty1' if use_vt or 'console=ttyAMA0' not in args else 'ttyAMA0'
    with open('/dev/'+tty,'r+b',buffering=0) as terminal:
        termios.tcflush(terminal.fileno(),termios.TCIFLUSH)
        if 'console=ttyAMA0' in args and use_vt:
            terminal.write(b'KIRIN RAM ONLY. Confirm before ENTER to restart.\\n')
    print('KIRIN RAM ONLY. Confirm before ENTER to restart.',flush=True)""")
    update('shutdown', shutdown)
    update('radio.py', radio_source(files['radio.py'][1]))
    path = 'payload/usr/local/bin/wifi'
    app = files[path][1]
    app = replace(app, b"'Wi-Fi service unavailable. Check the radio or the current connection.'",
                  b"'W0: No reply from Wi-Fi helper.'")
    app = replace(app, b'peer.settimeout(120)', b'peer.settimeout(125)')
    app = replace(app, b"peer.recv(256)", b"peer.makefile('rb').readline(256)")
    app = replace(app, b'    except OSError:\n        pass', b"""    except socket.timeout:
        result = 'W0: Wi-Fi helper timed out. Run kc.'
    except OSError as exc:
        result = 'W0: Wi-Fi helper error '+str(exc.errno or 0)+'.'""")
    update(path, app)
    path = 'payload/usr/local/lib/kirin/stats.py'
    stats = files[path][1]
    stats = replace(stats, b'import os', b'import os\nimport re')
    stats = replace(stats, b"    for word in ('access_verify'", b"""    try:
        channel += ' '+' '.join(re.findall(r'\\]\\s+([a-zA-Z_][a-zA-Z_0-9]*)\\+',
                                           (task/'stack').read_text())[:12])
    except OSError:
        pass
    for word in ('access_verify', 'netlink', 'cfg80211', 'snd_', 'drm_', 'usb_', 'ufs',
                 'squashfs', 'overlay', 'binder', 'mmc_', 'hisi_', 'kthread', 'msleep'""")
    stats = replace(stats, b"blocked.append(name+'/'+wait_kind(task))",
                    b"blocked.append(('kernel' if fields[1] == b'2' else name)+'/'+wait_kind(task))")
    stats = replace(stats, b"join(blocked[:3])", b"join(sorted(set(blocked))[:8])")
    stats = replace(stats, b"join(now[-1][:3])", b"join(sorted(set(now[-1]))[:8])")
    stats = replace(stats, b"        tmp.replace(folder/'summary')", b"""        tmp.replace(folder/'summary')
        try:
            with Path('/run/initramfs/run/radio-status').open('rb') as f:
                stage = f.read(8192).splitlines()[-1]
            code = stage if re.fullmatch(b'W[1-8]', stage) else b'waiting'
        except (IndexError, OSError):
            code = b'unavailable'
        (folder/'radio').write_bytes(b'Radio '+code+b'\\n')""")
    update(path, stats)
    # Keep a ready local server for GNOME without poking sound hardware during login.
    files['payload/etc/pulse/default.pa'] = (0o644, b""".fail
load-module module-augment-properties
load-module module-native-protocol-unix
load-module module-always-sink
load-module module-suspend-on-idle
""")
    files['payload/usr/local/bin/ksound'] = (0o755, b"""#!/bin/sh
set -eu
test "$(id -u)" = 1000 && grep -qw kirin_jammy_ram /proc/cmdline || exit 1
case "$*" in
    on)
        test -d /proc/asound/card0 || { echo 'No card 0'; exit 1; }
        if timeout 4 pactl list short modules | grep -qw module-alsa-card; then exit 1; fi
        timeout 8 pactl load-module module-alsa-card device_id=0 tsched=0
        ;;
    off) systemctl --user restart pulseaudio.service ;;
    *) echo 'ksound on  /  ksound off'; exit 1 ;;
esac
""")
    files['payload/usr/local/bin/kc'] = (0o755, b"""#!/bin/sh
cat /run/kirin-stats/radio /run/kirin-stats/summary
ps -C pulseaudio,gnome-shell,NetworkManager,wpa_supplicant,dhcpcd -o comm,stat,pcpu,rss
if timeout 3 pactl info >/dev/null; then echo 'Audio ready'; else echo 'Audio timeout'; fi
for card in /proc/asound/card[0-9]*; do test ! -d "$card" || basename "$card"; done
timeout 5 systemctl --no-pager --plain --no-legend --failed --type=service | head -3 | cut -d' ' -f1
""")
    return entry, files


def signature(cfg, base):
    public = dict(cfg, data='', swap='', anchor=0, disk='', parts=[])
    return sha256(FLAGS.encode()+pack(*parts(public, base))).hexdigest()
