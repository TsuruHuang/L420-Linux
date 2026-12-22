"""Independent extension on the four accepted Desktop RAM layers."""
import gzip
import json
from pathlib import Path
import stat

from lab.build import Cpio, check
from scripts import gnome_stage as stage
from scripts.collect import digest
from trial import desktop_build as desk
from trial.build import HERE, TERMINAL_FLAGS

FLAGS = TERMINAL_FLAGS+' kirin_gnome rdinit=/gnome-init'
PROOF = stage.CACHE/'tested.json'
RECOVERY = stage.CACHE/'recovery'


def bases():
    proof = json.loads((HERE.parent/'evidence/desktop.json').read_text())['lab']
    layers = [(RECOVERY/('kirin-'+name+'.gz')).read_bytes()
              for name in ('ubuntu-net', 'panel', 'panel-kms', 'desktop')]
    check(list(map(digest, layers)) == proof['layers']+[proof['desktop']], 'Desktop RAM changed')
    return layers


def entry():
    return (desk.entry().replace(b'kirin_desktop', b'kirin_gnome').replace(b'1200M', b'3600M')
            .replace(b' /desktop.py ', b' /gnome.py /gnome_session.py /desktop.py ')
            .replace(b'/desk_dns ', b'/gnome_dns ')
            .replace(b' -ISBu /panel/desktop.py', b' -ISBu /panel/gnome.py'))


def runtime():
    # Adapt only this extension. In particular keep the local tty1 radio and text fallback.
    source = (HERE/'desktop.py').read_text(encoding='utf8')
    source = source[:source.index('def run_desktop(')] + (HERE/'gnome_runtime.py').read_text(
        encoding='utf8') + '\n\n' + source[source.index('def close_users('):]
    for before, after in [
            ('kirin_desktop', 'kirin_gnome'), ('/desktop-init', '/gnome-init'),
            ("'-extension', 'GLX'", "'+extension', 'GLX'"),
            ('KIRIN DESKTOP', 'KIRIN GNOME'), ('Ctrl Alt Q to leave.', 'Use the Wi-Fi window to leave.'),
            ('        launch_radio()', '        configure_gnome()\n        launch_radio()')]:
        check(before in source, 'desktop hook '+before)
        source = source.replace(before, after)
    return source.encode()


def controls():
    # No JWM hotkeys in GNOME. Keep the local Wi-Fi window accessible through Alt+Tab.
    text = (HERE/'desk_app.py').read_text(encoding='utf8')
    for before, after in [
            ('650x850', '650x930'),
            ('window = tk.Tk()', "window = tk.Tk(className='KirinRadio' if sys.argv[1]=='control' else 'KirinNotes')"),
            ("'暂时隐藏', root.withdraw", "'最小化', root.iconify"),
            ("'WM_DELETE_WINDOW', root.withdraw", "'WM_DELETE_WINDOW', root.iconify"),
            ("    label(foot, 'Ctrl Alt T   打开终端        Ctrl Alt N   记事本', 20, MUTED)", """
    import subprocess as sp
    actions = tk.Frame(foot, bg=BG)
    actions.pack(fill='x', pady=6)
    for title, cmd in [('终端', ['/bin/bash', '/panel/desk_terminal']),
                       ('记事本', ['python3', '-ISB', '/panel/desk_app.py', 'notes'])]:
        button(actions, title, lambda a=cmd: sp.Popen(a, stdin=sp.DEVNULL), INK).pack(side='left', padx=5)
    button(actions, '返回文字', lambda: (RUN/'leave').touch()).pack(side='right')""".strip('\n')),
            ('Ctrl Alt Q   返回文字', 'Alt Tab   切换窗口')]:
        check(text.count(before) == 1, 'control hook')
        text = text.replace(before, after)
    return text.encode()


def addon(records):
    check(set(records) == set(stage.PACKAGES) and
          not set(records).intersection(desk.stage.PACKAGES+desk.panel_build.stage.PACKAGES+
                                        ['wpasupplicant', 'network-manager', 'gdm3']), 'package set')
    c = Cpio()
    for name, rec in sorted(records.items()):
        data = (stage.CACHE/Path(rec['Filename']).name).read_bytes()
        check(digest(data) == rec['SHA256'], 'package changed')
        c.add(name+'.deb', data, stat.S_IFREG | 0o600)
    c.add('gnome.py', runtime())
    c.add('desk_app.py', controls())
    c.add('gnome_session.py', (HERE/'gnome_session.py').read_bytes())
    c.add('gnome_dns', (HERE/'dns.py').read_bytes().replace(b'kirin_ethernet', b'kirin_gnome'))
    c.add('gnome-init', entry())
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, compresslevel=1, mtime=0)
