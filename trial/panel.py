"""Offline RAM trial PID 1. No disk or network services, no input permission changes."""
import os
import re
import signal
import stat
import struct
import subprocess as sp
import time
from pathlib import Path

ROOT = Path('/panel')
LOG = ROOT/'server.log'
AUTH = ROOT/'auth'
ENV = dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C', HOME='/home/ubuntu',
           DISPLAY=':7', XAUTHORITY=str(AUTH))
CLIENT = ['setpriv', '--reuid=1000', '--regid=1000', '--clear-groups', '--no-new-privs']
TIMEOUT = 45


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def guard(args, mounts, swaps):
    required = {'kirin_panel', 'kirin_terminal', 'kirin_ram_trial', 'root=/dev/ram0',
                'noresume', 'rdinit=/panel-init'}
    require(required <= set(args) and not any(
        a.startswith(('resume=', 'resume_offset=', 'systemd.force-hibernate=', 'fsck.',
                      'root=', 'rdinit=', 'kirin_')) and a not in required for a in args), 'boot flags')
    require(any(m[1:3] == ['/', 'tmpfs'] for m in mounts) and
            all(m[2] in ('tmpfs', 'devtmpfs', 'proc', 'sysfs', 'rootfs', 'devpts') for m in mounts)
            and len(swaps) == 1, 'RAM only')


def check_panel():
    import fcntl
    fb = Path('/sys/class/graphics/fb0')
    panel = Path('/sys/class/drm/card0-eDP-1')
    require((fb/'name').read_text().strip() == 'hisidrmfb' and
            (panel/'status').read_text().strip() == 'connected' and
            (panel/'modes').read_text().splitlines()[0] == '2160x1440', 'internal panel')
    check_mode()


def check_mode():
    import fcntl
    with open('/dev/fb0', 'rb', buffering=0) as dev:
        # FBIOGET_VSCREENINFO returns visible dimensions first, then the larger backing store.
        w, h, vw, vh, left, top, bpp = struct.unpack_from('7I', fcntl.ioctl(dev, 0x4600, bytes(160)))
    require((w, h, bpp) == (2160, 1440, 32) and left+w <= vw and top+h <= vh, 'visible mode')


def install_ram():
    stage = ROOT/'stage'
    stage.mkdir()
    for package in sorted(ROOT.glob('*.deb')):
        sp.run(['dpkg-deb', '-x', package, stage], check=True, timeout=12)
    for tree in ('etc', 'usr', 'lib', 'var'):
        if (stage/tree).is_dir():
            # Never truncate an inode already mapped by PID 1 (e.g. libexpat).
            sp.run(['cp', '-a', '--remove-destination', str(stage/tree)+'/.', '/'+tree+'/'],
                   check=True, timeout=12)
    sp.run(['ldconfig'], check=True, timeout=8)
    for name in ('/etc/X11', '/var/lib/xkb', '/tmp/.X11-unix', '/run/udev/data'):
        Path(name).mkdir(parents=True, exist_ok=True)
    Path('/tmp/.X11-unix').chmod(0o1777)


def input_roles(properties):
    flags = set(properties.splitlines())
    if 'ID_INPUT=1' not in flags:
        return []
    return [kind for kind in ('KEYBOARD', 'TOUCHPAD') if 'ID_INPUT_'+kind+'=1' in flags]


def configure():
    # No general device manager or rule execution. Classify event nodes only.
    config = (ROOT/'panel.conf').read_text() + """
Section "ServerFlags"
    Option "AutoAddDevices" "false"
    Option "AutoAddGPU" "false"
    Option "AllowEmptyInput" "true"
    Option "DontVTSwitch" "true"
EndSection
"""
    inputs = []
    for entry in sorted(Path('/sys/class/input').glob('event*')):
        if not re.fullmatch(r'event[0-9]+', entry.name):
            continue
        node = Path('/dev/input')/entry.name
        info = node.stat()
        require(stat.S_ISCHR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o007,
                'input permissions')
        result = sp.run(['udevadm', 'test-builtin', 'input_id', str(entry.resolve())],
                        capture_output=True, text=True, timeout=3)
        roles = input_roles(result.stdout)
        if result.returncode or len(roles) != 1:
            continue
        role, = roles
        # libinput reads device type from the RAM-only udev database.
        db = Path('/run/udev/data')/('c%d:%d' % (os.major(info.st_rdev), os.minor(info.st_rdev)))
        db.write_text('I:1\nE:ID_INPUT=1\nE:ID_INPUT_'+role+'=1\n')
        config += f"""
Section "InputDevice"
    Identifier "{entry.name}"
    Driver "libinput"
    Option "Device" "{node}"
    Option "Tapping" "on"
EndSection
"""
        inputs.append((entry.name, role))
    print('Detected keyboard / touchpad:', *(sum(r == k for _, r in inputs)
                                              for k in ('KEYBOARD', 'TOUCHPAD')))
    config += 'Section "ServerLayout"\n    Identifier "local"\n    Screen "screen"\n'
    for name, role in inputs:
        kind = 'CoreKeyboard' if role == 'KEYBOARD' else 'CorePointer'
        config += f'    InputDevice "{name}" "{kind}"\n'
    Path('/etc/X11/xorg.conf').write_text(config+'EndSection\n')


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=4)
        except sp.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)


def session():
    import secrets
    # Server reads its own copy. The client can never change server authorization.
    with AUTH.open('xb') as f:
        os.fchmod(f.fileno(), 0o600)
    try:
        sp.run(['xauth', '-q'], env=ENV, input=b'add :7 . '+secrets.token_hex(16).encode()+b'\n',
               check=True, timeout=4)
        private = ROOT/'server.auth'
        private.write_bytes(AUTH.read_bytes())
        private.chmod(0o600)
        os.chown(AUTH, 1000, 1000)
        server = sp.Popen(['/usr/lib/xorg/Xorg', ':7', 'vt2', '-noreset', '-nolisten', 'tcp',
                           '-auth', private, '-extension', 'GLX', '-logfile', LOG],
                          env=ENV, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                          start_new_session=True)
        try:
            deadline = time.monotonic()+12
            while not Path('/tmp/.X11-unix/X7').is_socket():
                require(server.poll() is None and time.monotonic() < deadline, 'Xorg startup')
                time.sleep(.1)
            app = sp.Popen(CLIENT+['python3', '-ISBu', '/panel/window.py', str(TIMEOUT)],
                           env=ENV, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.DEVNULL)
            try:
                result = app.communicate(timeout=TIMEOUT+10)[0]
                require(app.returncode == 0 and re.fullmatch(
                    rb'pixels OK  space [01]  move [01]  click [01]  (ESC|TIMEOUT)\n', result), 'window')
                return result.decode().strip()
            finally:
                stop(app)
        finally:
            stop(server)
    finally:
        AUTH.unlink(missing_ok=True)
        (ROOT/'server.auth').unlink(missing_ok=True)


def text_mode():
    import fcntl
    import termios
    with open('/dev/tty1', 'r+b', buffering=0) as tty:
        fcntl.ioctl(tty, 0x5606, 1)  # VT_ACTIVATE
        for _ in range(30):
            if struct.unpack_from('H', fcntl.ioctl(tty, 0x5603, bytes(6)))[0] == 1:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('console switch')
        fcntl.ioctl(tty, 0x4b3a, 0)  # KDSETMODE, KD_TEXT
        termios.tcflush(tty, termios.TCIFLUSH)
        tty.write(b'\033[?25h\n')


def trial():
    result = 'not started'
    try:
        configure()
        result = session()
    except Exception as exc:
        result = 'STOP '+type(exc).__name__+' '+str(exc)[:65]
    finally:
        text_mode()
    print('PANEL RESULT', result)
    if result.startswith('STOP') and LOG.exists():
        for line in [s for s in LOG.read_text(errors='replace').splitlines()
                     if '(EE)' in s and 'error,' not in s][:4]:
            print(line[:110])
    return result


def console():
    import fcntl
    import termios
    print('RAM console. Type exit to restart and let UOS start.')
    pid = os.fork()
    if not pid:
        try:
            os.setsid()
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            with open('/dev/tty1', 'r+b', buffering=0) as tty:
                fcntl.ioctl(tty, termios.TIOCSCTTY, 0)
                for fd in range(3):
                    os.dup2(tty.fileno(), fd)
            os.chdir('/home/ubuntu')
            os.execvpe('setpriv', CLIENT+['/bin/bash', '--noprofile', '--norc', '-i'],
                       dict(HOME='/home/ubuntu', USER='ubuntu', PATH=ENV['PATH'], TERM='linux',
                            PS1='ubuntu RAM $ '))
        finally:
            os._exit(1)
    return os.waitpid(pid, 0)[1] == 0


def main():
    import ctypes
    require(os.getpid() == 1 and os.getuid() == 0, 'RAM PID 1 only')
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        guard(Path('/proc/cmdline').read_text().split(),
              [m.split() for m in Path('/proc/mounts').read_text().splitlines()],
              Path('/proc/swaps').read_text().splitlines())
        print('KIRIN PANEL - RAM only. SPACE, move, click. ESC or 45 s to finish.')
        try:
            check_panel()
            install_ram()
            trial()
        except Exception as exc:
            print('PANEL STOP', type(exc).__name__, str(exc)[:70])
        if console():
            print('Returning to UOS')
            time.sleep(2)
            ctypes.CDLL(None).reboot(0x01234567)
    except Exception as exc:
        print('PANEL STOP', type(exc).__name__, str(exc)[:70])
    while True:
        print('Type exit and press ENTER to return to UOS.')
        with open('/dev/tty1', 'rb', buffering=0) as tty:
            if tty.readline(16).strip() == b'exit':
                ctypes.CDLL(None).reboot(0x01234567)


if __name__ == '__main__':
    main()
