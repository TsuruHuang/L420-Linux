"""Run only the selected ARM64 trial in a private, offline session on GNOME RAM."""
import os
from pathlib import Path
import subprocess as sp
import sys

HOME = Path('/home/ubuntu')
BASE = HOME/'kirin-apps'
USR = BASE/'runtime/usr'
CHAT = Path('/dev/shm/kirin-8bc0ba9be596/usr')
APPS = {
    'calc': ('计算器', 'gnome-calculator', 'org.gnome.Calculator'),
    'edit': ('文本编辑器', 'gnome-text-editor', 'org.gnome.TextEditor'),
    'fonts': ('字体查看器', 'gnome-font-viewer', 'org.gnome.font-viewer'),
    'chat': ('ChatGPT · Codex 离线预览', 'chatgpt', 'chatgpt'),
}


def check():
    if (os.getuid() != 1000 or os.environ.get('DISPLAY') != ':7' or
            'kirin_gnome' not in Path('/proc/cmdline').read_text().split() or
            sp.check_output(['findmnt', '-nro', 'FSTYPE', '/']).strip() != b'tmpfs'):
        raise SystemExit('GNOME RAM only')


def launch(name):
    _, binary, _ = APPS[name]
    # Virtual tunnel interfaces can exist even in an empty namespace.
    for args in (['-o', 'link', 'show', 'up'], ['-o', 'addr'], ['route', 'show', 'table', 'all'],
                 ['-6', 'route', 'show', 'table', 'all']):
        if sp.check_output(['/usr/sbin/ip', *args]).strip():
            raise SystemExit('expected offline namespace')
    root = CHAT if name == 'chat' else USR
    runtime = BASE/'run'/name
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    home = BASE/'profile' if name == 'chat' else HOME
    home.mkdir(mode=0o700, exist_ok=True)
    env = dict(HOME=str(home), USER='ubuntu', LOGNAME='ubuntu', LANG='C.UTF-8',
               PATH=f'{USR}/bin:/usr/bin:/bin', DISPLAY=':7', XAUTHORITY='/panel/auth',
               LD_LIBRARY_PATH=str(USR/'lib/aarch64-linux-gnu'), XDG_RUNTIME_DIR=str(runtime),
               XDG_DATA_DIRS=f'{USR}/share:/usr/share', XDG_SESSION_TYPE='x11',
               XDG_CURRENT_DESKTOP='GNOME', GTK_A11Y='none', GSETTINGS_BACKEND='memory',
               GDK_BACKEND='x11', GSK_RENDERER='cairo', LIBGL_ALWAYS_SOFTWARE='1',
               LP_NUM_THREADS='3', GALLIUM_DRIVER='llvmpipe')
    os.chdir(home)
    os.execve('/usr/bin/dbus-run-session',
              ['dbus-run-session', '--', str(root/'bin'/binary)], env)


def publish(name):
    display, binary, icon = APPS[name]
    root = CHAT if name == 'chat' else USR
    if not (root/'bin'/binary).is_file():
        raise SystemExit('missing executable')
    shortcut = HOME/'.local/share/applications'/f'kirin-{name}.desktop'
    shortcut.parent.mkdir(parents=True, exist_ok=True)
    image = root/'share/icons/hicolor/scalable/apps'/f'{icon}.svg'
    if name == 'chat':
        image = CHAT/'lib/chatgpt/resources/icon-chatgpt.png'
    with shortcut.open('x') as f:
        f.write('[Desktop Entry]\nType=Application\nTerminal=false\n')
        f.write(f'Name={display}\nKeywords={binary};{name};\n')
        f.write(f'Icon={image if image.is_file() else "applications-development"}\n')
        f.write(f'Exec=/usr/bin/python3 -ISB {Path(__file__).resolve()} run {name}\n')


if __name__ == '__main__':
    check()
    os.umask(0o077)
    action, name = sys.argv[1:]
    if name not in APPS:
        raise SystemExit('unknown trial')
    if action == 'run':
        os.execv('/usr/bin/unshare', ['unshare', '--user', '--map-current-user', '--net',
                                     '/usr/bin/python3', '-ISB', str(Path(__file__).resolve()), 'offline', name])
    elif action == 'offline':
        launch(name)
    elif action == 'publish':
        publish(name)
    else:
        raise SystemExit('unknown action')
