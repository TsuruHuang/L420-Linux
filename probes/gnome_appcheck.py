"""Observe only test-process window dimensions and state. No titles or pixel reads."""
import ctypes as c
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import tempfile
import time


def bind(fn, result, *args):
    fn.restype = result
    fn.argtypes = args
    return fn


class Attributes(c.Structure):
    _fields_ = [('x', c.c_int), ('y', c.c_int), ('width', c.c_int), ('height', c.c_int),
                ('border', c.c_int), ('depth', c.c_int), ('visual', c.c_void_p), ('root', c.c_ulong),
                ('cls', c.c_int), ('gravity', c.c_int), ('win', c.c_int), ('back', c.c_int),
                ('planes', c.c_ulong), ('pixel', c.c_ulong), ('save', c.c_int),
                ('cmap', c.c_ulong), ('installed', c.c_int), ('map_state', c.c_int),
                ('padding', c.c_ulong * 12)]


def renderers(sid):
    states = []
    for path in Path('/proc').glob('[0-9]*'):
        try:
            if os.getsid(int(path.name)) != sid or (path/'exe').resolve().name != 'ChatGPT':
                continue
            if b'--type=renderer' not in (path/'cmdline').read_bytes().split(b'\0'):
                continue
            states.append(bool(re.search(r'^Seccomp:\s+2$', (path/'status').read_text(), re.M)))
        except OSError:
            continue
    return dict(render_count=len(states), filtered=sum(states))


def observe(proc, name):
    lib = c.CDLL('libX11.so.6')
    P, U, I = c.c_void_p, c.c_ulong, c.c_int
    display = bind(lib.XOpenDisplay, P, P)(None)
    if not display:
        raise RuntimeError('no display')
    root = bind(lib.XDefaultRootWindow, U, P)(display)
    atom = bind(lib.XInternAtom, U, P, c.c_char_p, I)
    prop = bind(lib.XGetWindowProperty, I, P, U, U, c.c_long, c.c_long, I, U, P, P, P, P, P)
    attrs = bind(lib.XGetWindowAttributes, I, P, U, P)
    free = bind(lib.XFree, I, P)
    error = c.CFUNCTYPE(I, P, P)(lambda *_: 0)
    bind(lib.XSetErrorHandler, P, P)(error)

    def values(window, key):
        ptr = c.POINTER(U)()
        fmt, typ, n, extra = I(), U(), U(), U()
        rc = prop(display, window, atom(display, key, 1), 0, 512, 0, 0, c.byref(typ),
                  c.byref(fmt), c.byref(n), c.byref(extra), c.byref(ptr))
        try:
            return list(ptr[:n.value]) if not rc and ptr and fmt.value == 32 else []
        finally:
            if ptr:
                free(ptr)

    started = time.monotonic()
    first = None
    while proc.poll() is None and time.monotonic() - started < 32:
        visible = False
        for win in values(root, b'_NET_CLIENT_LIST'):
            pids = values(win, b'_NET_WM_PID')
            if len(pids) != 1 or not 1 <= pids[0] < 2**31:
                continue
            try:
                if os.getsid(pids[0]) != proc.pid:
                    continue
            except OSError:
                continue
            a = Attributes()
            if not attrs(display, win, c.byref(a)) or a.map_state != 2 or min(a.width, a.height) < 100:
                continue
            visible = True
            if first is None:
                first = time.monotonic()
            if time.monotonic() - first > (8 if name == 'chat' else 2):
                return dict(viewable=True, size=[a.width, a.height], seconds_to_show=round(first-started, 2))
        if not visible:
            first = None
        time.sleep(.2)
    return dict(viewable=False, status=proc.poll())


def main():
    path, name = sys.argv[1:]
    if os.getuid() != 1000 or not re.fullmatch('/home/ubuntu/apps-[a-f0-9]{12}.py', path):
        raise SystemExit('invalid launcher')
    if c.CDLL(None).prctl(36, 1, 0, 0, 0):  # PR_SET_CHILD_SUBREAPER
        raise SystemExit('cannot reap trial children')
    with tempfile.TemporaryFile() as log:
        proc = sp.Popen(['/usr/bin/python3', '-ISB', path, 'run', name], stdin=sp.DEVNULL,
                        stdout=log, stderr=log, start_new_session=True)
        try:
            result = observe(proc, name)
            if name == 'chat' and result['viewable']:
                result.update(renderers(proc.pid))
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=5)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                try:
                    if not os.waitpid(-1, os.WNOHANG)[0]:
                        time.sleep(.1)
                except ChildProcessError:
                    break
        log.seek(0)
        data = log.read(65536).lower()
        result['diagnostics'] = [s for s in ['fatal', 'segmentation fault', 'sandbox', 'no such file',
                                 'error while loading', 'cannot open display', 'traceback',
                                 'failed to launch', 'gpu process', 'renderer process crashed']
                                 if s.encode() in data]
        result['components'] = sorted(set(m.decode() for m in re.findall(
            rb'[a-z_]+\.cc|[a-z_-]+\.js|[a-z_-]+\.so(?:\.\d+)?|system_bus_socket|chrome-sandbox|'
            rb'no usable sandbox|initializesandbox|namespace sandbox|net::err_[a-z_]+', data)))
        result['sandbox_warning'] = any(b'sandbox' in line and b'warning' in line
                                        for line in data.splitlines())
        print(json.dumps({name: result}))


if __name__ == '__main__':
    main()
