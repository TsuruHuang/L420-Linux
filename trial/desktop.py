"""PID 1 for the L420 RAM desktop. Only Xorg and the fixed radio service need device access."""
import ctypes
import os
from pathlib import Path
import runpy
import signal
import subprocess as sp
import time

ROOT = Path('/panel')
HOME = Path('/home/ubuntu')
RUN = Path('/run/desk')
LIMIT = 3600
P = runpy.run_path('/panel/panel.py')
require, stop = P['require'], P['stop']
ENV = dict(P['ENV'], PATH='/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin',
           LC_ALL='C.UTF-8', LANG='C.UTF-8', SHELL='/bin/bash', USER='ubuntu',
           LOGNAME='ubuntu', XDG_RUNTIME_DIR=str(RUN), TZ='UTC')
aborted = False


def guard():
    args = Path('/proc/cmdline').read_text().split()
    require(args.count('kirin_desktop') == args.count('rdinit=/desktop-init') == 1 and
            'kirin_panel' not in args and 'rdinit=/panel-init' not in args, 'desktop flags')
    args.remove('kirin_desktop')
    args.remove('rdinit=/desktop-init')
    P['guard'](args+['kirin_panel', 'rdinit=/panel-init'],
               [m.split() for m in Path('/proc/mounts').read_text().splitlines()],
               Path('/proc/swaps').read_text().splitlines())
    require(not Path('/usr/sbin/wpa_supplicant').exists() and
            not Path('/etc/kirin/authorized_keys').exists(), 'unexpected network tools')


def wifi():
    """No remote login. Keep the original tty1 check and one local WPA2 connection."""
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C', HOME='/root')
    stack = runpy.run_path('/panel/network.py')
    stack['HERE'].mkdir(mode=0o700)
    require(os.access('/opt/kirin-wifi/wpa_supplicant', os.X_OK), 'vendor client')

    def local(nic):
        if nic != 'wlan0' or not stack['address'](nic):
            return False
        Path('/run/desktop-lan').touch(exist_ok=False)
        return True

    stack['connect'].__globals__['serve'] = local
    stack['radio']()


def launch_radio():
    pid = os.fork()
    if not pid:
        try:
            os.setsid()
            os.umask(0o077)
            # Only fixed status strings are public. DHCP and the radio config remain private.
            Path('/run/radio-status').touch()
            Path('/run/radio-status').chmod(0o644)
            wifi()
        except BaseException:
            Path('/run/desktop-radio-failed').touch()
        os._exit(0)
    return pid


def init_ram():
    P['install_ram']()
    pts = Path('/dev/pts')
    pts.mkdir(exist_ok=True)
    require(not os.path.ismount(pts), 'unexpected terminal mount')
    sp.run(['mount', '-t', 'devpts', 'devpts', pts, '-o', 'gid=5,mode=620'], check=True, timeout=5)
    RUN.mkdir(mode=0o700)
    os.chown(RUN, 1000, 1000)
    P['configure']()
    sp.run(['fc-cache', '-s'], check=True, timeout=60, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    for name in ('jwm', 'xterm'):
        output = sp.check_output(['ldd', '/usr/bin/'+name], timeout=5)
        require(b'not found' not in output, name+' dependencies')


def app(args, stdin=sp.DEVNULL):
    return sp.Popen(P['CLIENT']+args, cwd=HOME, env=ENV, stdin=stdin, stdout=sp.DEVNULL,
                    stderr=sp.DEVNULL, start_new_session=True)


def run_desktop(server):
    children = []
    try:
        wm = app(['/usr/bin/jwm', '-f', '/panel/desk.jwmrc'])
        children.append(wm)
        time.sleep(.8)
        require(wm.poll() is None, 'window manager')
        # Only this local application has tty1 as its read-only stdin. It never reads keys
        # from the terminal; the original vendor helper verifies this descriptor on connect.
        with open('/dev/tty1', 'rb', buffering=0) as tty:
            controls = app(['python3', '-ISB', '/panel/desk_app.py', 'control'], tty)
        children.append(controls)
        deadline = time.monotonic()+25
        while not (RUN/'ready').is_file():
            require(controls.poll() is None and time.monotonic() < deadline, 'control startup')
            time.sleep(.15)
        terminal = app(['/bin/bash', '/panel/desk_terminal'])
        children.append(terminal)
        time.sleep(1)
        require(terminal.poll() is None, 'terminal startup')
        finish = time.monotonic()+LIMIT
        while not aborted and time.monotonic() < finish:
            require(server.poll() is None, 'display closed')
            if controls.poll() is not None or wm.poll() is not None:
                break
            terminal.poll()
            time.sleep(.25)
    finally:
        for child in reversed(children):
            stop(child)


def close_users():
    # The only non-root account running on this isolated tmpfs belongs to this session.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in Path('/proc').glob('[0-9]*'):
            try:
                if p.stat().st_uid == 1000:
                    os.kill(int(p.name), sig)
            except ProcessLookupError:
                pass
            except FileNotFoundError:
                pass
        time.sleep(.25)
    while True:
        try:
            if not os.waitpid(-1, os.WNOHANG)[0]:
                break
        except ChildProcessError:
            break


def display():
    import secrets
    auth = P['AUTH']
    private = ROOT/'server.auth'
    try:
        auth.touch(mode=0o600, exist_ok=False)
        sp.run(['xauth', '-q'], env=ENV, input=b'add :7 . '+secrets.token_hex(16).encode()+b'\n',
               check=True, timeout=4)
        with private.open('xb') as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(auth.read_bytes())
        os.chown(auth, 1000, 1000)
        server = sp.Popen(['/usr/lib/xorg/Xorg', ':7', 'vt2', '-noreset', '-nolisten', 'tcp',
                           '-auth', private, '-extension', 'GLX', '-logfile', P['LOG']],
                          env=P['ENV'], stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                          start_new_session=True)
        try:
            deadline = time.monotonic()+15
            while not Path('/tmp/.X11-unix/X7').is_socket():
                require(server.poll() is None and time.monotonic() < deadline, 'Xorg startup')
                time.sleep(.1)
            run_desktop(server)
        finally:
            stop(server)
    finally:
        try:
            close_users()
            auth.unlink(missing_ok=True)
            private.unlink(missing_ok=True)
        finally:
            P['text_mode']()


def abort(*_):
    global aborted
    aborted = True


def main():
    require(os.getpid() == 1 and os.getuid() == 0, 'RAM PID 1 only')
    signal.signal(signal.SIGINT, abort)
    guard()
    print('KIRIN DESKTOP - RAM only. Ctrl Alt Q to leave. Preparing the desktop ...')
    try:
        P['check_panel']()
        init_ram()
        launch_radio()
        display()
        print('KIRIN DESKTOP - closed. Local Wi-Fi:',
              'LAN address received' if Path('/run/desktop-lan').is_file() else 'not confirmed')
    except Exception as exc:
        print('KIRIN DESKTOP STOP', type(exc).__name__, str(exc)[:70])
    if P['console']():
        ctypes.CDLL(None).reboot(0x01234567)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('DESKTOP STOP', type(exc).__name__)
    while True:
        print('Type exit and press ENTER to return to UOS.')
        with open('/dev/tty1', 'rb', buffering=0) as tty:
            if tty.readline(16).strip() == b'exit':
                ctypes.CDLL(None).reboot(0x01234567)
