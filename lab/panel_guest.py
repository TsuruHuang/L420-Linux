"""Only in the diskless QEMU overlay. Exercise real libinput through kernel uinput."""
import fcntl
import os
from pathlib import Path
import runpy
import struct
import faulthandler
import subprocess as sp
import time


def device(pad):
    f = open('/dev/uinput', 'wb', buffering=0)

    def bit(field, value):
        fcntl.ioctl(f, 0x40045500+field, value)

    bit(100, 1)
    if pad:
        bit(100, 3)
        bit(110, 0)
        bit(110, 2)
        for k in (272, 325, 330, 333, 334):
            bit(101, k)
        for code, maximum in ((0, 1200), (1, 800), (47, 1), (53, 1200), (54, 800), (57, 65535)):
            bit(103, code)
            fcntl.ioctl(f, 0x401c5504, struct.pack('H2x6i', code, 0, 0, maximum, 0, 0,
                                                  0 if code in (47, 57) else 10))
    else:
        for k in range(1, 84):
            bit(101, k)
    name = b'Lab Touchpad' if pad else b'Lab Keyboard'
    fcntl.ioctl(f, 0x405c5503, struct.pack('4H80sI', 3, 1, 2+int(pad), 1, name, 0))
    fcntl.ioctl(f, 0x5501)
    return f


def emit(dev, *changes):
    for typ, code, value in (*changes, (0, 0, 0)):
        dev.write(struct.pack('qqHHi', 0, 0, typ, code, value))
    time.sleep(.035)


def inject(keyboard, pad):
    for _ in range(180):
        if Path('/tmp/.X11-unix/X7').is_socket():
            break
        time.sleep(.1)
    # Check the actual framebuffer contents, independently of the X11 window's own pixels.
    with open('/dev/fb0', 'rb', buffering=0) as fb:
        for _ in range(80):
            if (os.pread(fb.fileno(), 4, 4*(230*2160+310))[:3] == bytes.fromhex('b6e153')
                    and os.pread(fb.fileno(), 4, 4*(211*2160+280))[:3] == bytes.fromhex('351f10')):
                print('PANEL-LAB FRAMEBUFFER')
                break
            time.sleep(.1)
        else:
            os._exit(2)
    time.sleep(.5)
    for _ in range(2):
        emit(keyboard, (1, 57, 1))
        emit(keyboard, (1, 57, 0))
        time.sleep(.45)
        emit(pad, (1, 330, 1), (1, 325, 1), (3, 47, 0), (3, 57, 12),
             (3, 53, 400), (3, 54, 300), (3, 0, 400), (3, 1, 300))
        for x in range(410, 650, 12):
            emit(pad, (3, 53, x), (3, 0, x))
        emit(pad, (1, 272, 1))
        emit(pad, (1, 272, 0))
        emit(pad, (1, 330, 0), (1, 325, 0), (3, 57, -1))
        time.sleep(.2)
        emit(keyboard, (1, 1, 1))
        emit(keyboard, (1, 1, 0))
        time.sleep(.5)
        if not Path('/tmp/.X11-unix/X7').exists():
            break


def test_console(ns, keyboard):
    child = os.fork()
    if not child:
        time.sleep(1)
        # Type 'touch ready' and 'exit' on the emulated keyboard, never through stdin.
        for code in (20, 24, 22, 46, 35, 57, 19, 18, 30, 32, 21, 28, 18, 45, 23, 20, 28):
            emit(keyboard, (1, code, 1))
            emit(keyboard, (1, code, 0))
        os._exit(0)
    assert ns['console']()
    os.waitpid(child, 0)
    marker = Path('/home/ubuntu/ready')
    assert marker.stat().st_uid == 1000
    marker.unlink()
    print('PANEL-LAB TTY1')


def main():
    faulthandler.enable()
    assert os.getpid() == 1 and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
    assert 'kirin_panel' in Path('/proc/cmdline').read_text().split()
    assert not [p for p in Path('/sys/block').iterdir() if p.name.startswith(('vd','sd','mmc','nvme'))]
    ns = runpy.run_path('/panel/panel.py')
    ns['guard'](Path('/proc/cmdline').read_text().split(),
                [m.split() for m in Path('/proc/mounts').read_text().splitlines()],
                Path('/proc/swaps').read_text().splitlines())
    keyboard, pad = device(False), device(True)
    for line in sp.check_output(['dmesg'], text=True).splitlines():
        if any(key in line for key in ('framebuffer', 'simpledrm', 'fb0', 'fc000000', 'drm]')):
            print(line)
    print('Framebuffer', Path('/sys/class/graphics/fb0/name').read_text().strip())
    ns['check_mode']()
    ns['install_ram']()
    print('PANEL-LAB RAM')
    script = ns['session'].__globals__
    for mode, seconds in [('ESC', 16), ('TIMEOUT', 3), ('FAIL', 3)]:
        if mode == 'ESC':
            child = os.fork()
            if not child:
                inject(keyboard, pad)
                os._exit(0)
        if mode == 'FAIL':
            Path('/panel/panel.conf').write_text('invalid config\n')
        script['TIMEOUT'] = seconds
        result = ns['trial']()
        if mode == 'ESC':
            assert os.waitpid(child, 0)[1] == 0
        if mode == 'FAIL':
            assert result.startswith('STOP')
        else:
            expected = '1  move 1  click 1  ESC' if mode == 'ESC' else '0  move 0  click 0  TIMEOUT'
            assert result == 'pixels OK  space '+expected
        assert not Path('/tmp/.X11-unix/X7').exists()
        assert not Path('/panel/auth').exists() and not Path('/panel/server.auth').exists()
        assert not any(p.read_text().strip() == 'Xorg' for p in Path('/proc').glob('[0-9]*/comm'))
        print('PANEL-LAB CLOSED', mode)
        test_console(ns, keyboard)
    print('PANEL-LAB PASS')


try:
    main()
except Exception:
    import traceback
    traceback.print_exc()
    if Path('/panel/server.log').exists():
        for line in Path('/panel/server.log').read_text().splitlines():
            if any(s in line for s in ('(EE)', 'libinput', 'event', 'VT number', 'Touchpad', 'Keyboard')):
                print(line[:160])
    print('LAB-FAILED')
time.sleep(20)
