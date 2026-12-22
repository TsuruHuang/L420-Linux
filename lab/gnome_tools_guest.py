"""Only appended to the QEMU driver."""


def mouse_device():
    f = open('/dev/uinput', 'wb', buffering=0)
    for field, values in [(100, [1,2]), (101, [272,273,274]), (102, [0,1,8])]:
        for value in values:
            fcntl.ioctl(f, 0x40045500+field, value)
    fcntl.ioctl(f, 0x405c5503, struct.pack('4H80sI', 3, 1, 8, 1, b'Lab Mouse', 0))
    fcntl.ioctl(f, 0x5501)
    return f


def check_inputs(dev, mouse):
    sp.run(D['P']['CLIENT']+['python3','-ISB','-c', """
import ctypes as c
x = c.CDLL('libX11.so.6')
x.XOpenDisplay.restype = c.c_void_p
d = c.c_void_p(x.XOpenDisplay(None))
assert d.value
syms = [x.XkbKeycodeToKeysym(d,k,0,0) for k in [111,113,114,116]]
print('ARROW-MAP', syms, flush=True)
x.XCloseDisplay(d)
"""], env=D['ENV'], check=True)
    def pointer():
        cmd = 'import tkinter as t; a=t.Tk(); a.withdraw(); print(a.winfo_pointerx()); a.destroy()'
        return int(sp.check_output(D['P']['CLIENT']+['python3','-ISB','-c',cmd],
                                   env=D['ENV'], timeout=15))
    before = pointer()
    for _ in range(8):
        emit(mouse, (2, 0, 4))
    time.sleep(1)
    assert pointer() > before
    emit(mouse, (1, 272, 1))
    emit(mouse, (1, 272, 0))
    print('MOUSE-MOVE')

    def arrow(code):
        emit(dev, (1, code, 1))
        emit(dev, (1, code, 0))

    def expect(name):
        path = Path('/home/ubuntu')/name
        wait_file(path, 12)
        assert path.stat().st_uid == 1000
        path.unlink()

    chars(dev, 'touch end')
    arrow(105)
    arrow(105)
    chars(dev, 'x')
    arrow(106)
    chars(dev, 't\n')
    expect('exntd')
    arrow(103)
    chars(dev, '\n')
    expect('exntd')
    chars(dev, 'touch down')
    arrow(103)
    arrow(108)
    chars(dev, '\n')
    expect('down')
    chars(dev, 'arrows\n')
    time.sleep(1)
    for key in (103, 105, 106, 108):
        arrow(key)
    time.sleep(1)
    chars(dev, 'touch checked\n')
    expect('checked')
    print('ARROWS-OK')


def check_reopen(dev, shell):
    text = sp.check_output(D['P']['CLIENT']+['/bin/bash', '/panel/desk_shell'],
                           env=D['ENV'], cwd=D['HOME'], timeout=20)
    assert b'Display   2160x1440' in text and b'Hz (mode)' in text, text
    print('ACTIVE-MODE')
    time.sleep(2)
    emit(dev, (1, 56, 1), (1, 62, 1))
    emit(dev, (1, 62, 0), (1, 56, 0))
    for _ in range(150):
        if not (RUN/'ready').exists():
            break
        time.sleep(.1)
    assert not (RUN/'ready').exists() and (shell/'comm').read_text().strip() == 'gnome-shell'
    assert not any(b'desk_app.py\x00control' in (p/'cmdline').read_bytes()
                   for p in Path('/proc').glob('[0-9]*') if p.stat().st_uid == 1000)
    (RUN/'open').touch()
    wait_file(RUN/'ready', 20)
    print('WINDOW-REOPENED')
