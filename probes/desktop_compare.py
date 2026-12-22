"""UOS only, non-root. Return fixed categories. Never print support text or process paths."""
import json
import os
from pathlib import Path
import re
import subprocess as sp


def classify(info):
    text = info.lower()
    renderer = next((line for line in text.splitlines() if 'opengl renderer string:' in line), '')
    return dict(
        renderer=next((s for s in ('llvmpipe', 'softpipe', 'mali') if s in renderer),
                      'other' if renderer else 'unknown'),
        compositing=next((s for s in ('opengl es', 'opengl', 'qpainter', 'xrender')
                          if 'compositing type: '+s in text), 'unknown'),
        direct='direct rendering: yes' in text if 'direct rendering:' in text else None,
        vsync=next((s for s in ('yes', 'no', 'true', 'false')
                    if re.search(r'(?:vertical sync|vsync):\s*'+s+r'\b', text)), 'unknown'))


def query():
    socket = Path('/run/user')/str(os.getuid())/'bus'
    if not socket.is_socket() or socket.stat().st_uid != os.getuid():
        return {'status':'no standard session socket'}
    if not Path('/usr/bin/gdbus').is_file():
        return {'status':'gdbus unavailable'}
    env = dict(LC_ALL='C', PATH='/usr/bin:/bin', DBUS_SESSION_BUS_ADDRESS='unix:path='+str(socket))

    def call(dest, path, method, *args):
        cmd = ['/usr/bin/gdbus', 'call', '--session', '--dest', dest, '--object-path', path,
               '--method', method, *args]
        return sp.check_output(cmd, env=env, timeout=5, stderr=sp.DEVNULL).decode(errors='replace')

    try:
        reply = call('org.freedesktop.DBus', '/org/freedesktop/DBus',
                     'org.freedesktop.DBus.GetNameOwner', 'org.kde.KWin')
        owner = re.search(r"':([0-9]+\.[0-9]+)'", reply)
        if not owner:
            return {'status':'no active owner'}
        info = call(':'+owner.group(1), '/KWin', 'org.kde.KWin.supportInformation')
        return dict(status='ok', **classify(info.replace('\\n', '\n')))
    except (OSError, sp.SubprocessError):
        return {'status':'session query unavailable'}


def main():
    if os.getuid() == 0 or os.uname().release != '5.4.96-arm64-desktop' or not re.search(
            r'^ID="?uos"?$', Path('/etc/os-release').read_text(), re.I | re.M):
        raise SystemExit('UOS ordinary user only')
    found = []
    for p in Path('/proc').glob('[0-9]*'):
        try:
            if p.stat().st_uid != os.getuid():
                continue
            name = (p/'comm').read_text().strip()
            if name not in ('kwin_wayland', 'kwin_x11', 'Xwayland', 'deepin-wm', 'dde-kwin'):
                continue
            row = dict(program=name)
            found.append(row)
            try:
                with (p/'maps').open(errors='replace') as stream:
                    mapped = stream.read(1 << 23)
                    libs = [s for s in ('libmali', 'libwayland-server', 'swrast_dri', 'libLLVM',
                                        'libgbm', 'libEGL', 'libGLES') if s in mapped]
                row.update(mapped=libs)
            except OSError:
                row.update(mapped='unreadable')
        except OSError:
            pass
    print(json.dumps(dict(processes=found, kwin=query()), sort_keys=True))


if __name__ == '__main__':
    main()
