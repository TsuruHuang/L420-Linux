"""Unprivileged X11 session. No login manager or system service activation."""
import os
from pathlib import Path
import subprocess as sp
import time

RUN = Path('/run/desk')


def main():
    if os.getuid() != 1000 or os.getgroups() or os.ttyname(0) != '/dev/tty1':
        raise SystemExit('local console only')
    # A dedicated, unprivileged bus for optional system-service queries.
    bus = sp.Popen(['dbus-daemon', '--session', '--nofork', '--nopidfile',
                    '--address='+os.environ['DBUS_SYSTEM_BUS_ADDRESS']], stdin=sp.DEVNULL)
    for _ in range(60):
        if (RUN/'local-bus').is_socket():
            break
        time.sleep(.1)
    else:
        raise RuntimeError('local bus')
    shell = sp.Popen(['gnome-shell', '--x11', '--mode=ubuntu'], stdin=sp.DEVNULL)
    sp.run(['gdbus', 'wait', '--session', '--timeout', '100', 'org.gnome.Shell'],
           stdin=sp.DEVNULL, check=True, timeout=110)
    print('GNOME Shell ready')
    controls = sp.Popen(['python3', '-ISB', '/panel/desk_app.py', 'control'])
    for _ in range(250):
        if (RUN/'ready').is_file():
            break
        if controls.poll() is not None:
            raise RuntimeError('control startup')
        time.sleep(.1)
    else:
        raise RuntimeError('control timeout')
    terminal = sp.Popen(['/bin/bash', '/panel/desk_terminal'], stdin=sp.DEVNULL)
    time.sleep(1)
    if terminal.poll() is not None:
        raise RuntimeError('xterm startup')
    (RUN/'started').touch()
    while controls.poll() is None:
        if shell.poll() is not None or bus.poll() is not None:
            raise RuntimeError('GNOME stopped')
        terminal.poll()
        time.sleep(.3)
    raise SystemExit(controls.returncode)


if __name__ == '__main__':
    main()
