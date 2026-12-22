"""Unprivileged, local X11 test window. Report booleans only, never key history."""
import ctypes as c
import math
import os
import select
import sys
import time

if (os.getuid(), os.geteuid(), os.getgid(), os.getgroups()) != (1000, 1000, 1000, []):
    raise SystemExit('ordinary user only')
if os.environ.get('DISPLAY') != ':7' or not 1 <= int(sys.argv[1]) <= 45:
    raise SystemExit('local panel only')

lib = c.CDLL('libX11.so.6')
P, I, U, L = c.c_void_p, c.c_int, c.c_uint, c.c_ulong


def call(name, result, *args):
    fn = getattr(lib, 'X'+name)
    fn.argtypes, fn.restype = args, result
    return fn


d = call('OpenDisplay', P, c.c_char_p)(None)
if not d or (call('DisplayWidth', I, P, I)(d, 0), call('DisplayHeight', I, P, I)(d, 0)) != (2160, 1440):
    raise SystemExit('mode')
root = call('DefaultRootWindow', L, P)(d)
bg, card, ink, mint, muted = 0x101F35, 0x1D3350, 0xECF4FF, 0x53E1B6, 0xA2BDD9
win = call('CreateSimpleWindow', L, P, L, I, I, U, U, U, L, L)(d, root, 0, 0, 2160, 1440, 0, 0, bg)
call('SelectInput', I, P, L, L)(d, win, 1 | 4 | 64 | 32768)
call('MapWindow', I, P, L)(d, win)
call('SetInputFocus', I, P, L, I, L)(d, win, 1, 0)
gc = call('CreateGC', P, P, L, L, P)(d, win, 0, None)
color = call('SetForeground', I, P, P, L)
fill = call('FillRectangle', I, P, L, P, I, I, U, U)
flush = call('Flush', I, P)
# 5x7 glyphs, independent of fonts installed on the host or in the RAM system.
glyphs = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ', [
    '0e11111f111111', '1e11111e11111e', '0f10101010100f', '1e11111111111e',
    '1f10101e10101f', '1f10101e101010', '0f10101311110f', '1111111f111111',
    '0e04040404040e', '0702020212120c', '11121418141211', '1010101010101f',
    '111b1515111111', '11191513111111', '0e11111111110e', '1e11111e101010',
    '0e11111115120d', '1e11111e141211', '0f10100e01011e', '1f040404040404',
    '1111111111110e', '11111111110a04', '1111111515150a', '11110a040a1111',
    '11110a04040404', '1f01020408101f', '0e11131519110e', '040c040404040e',
    '0e11010204081f', '1e01010e01011e', '02060a121f0202', '1f10101e01011e',
    '0e10101e11110e', '1f010204080808', '0e11110e11110e', '0e11110f01010e',
    '00000000000000']))


def rect(x, y, w, h, rgb):
    color(d, gc, rgb)
    fill(d, win, gc, x, y, w, h)


def label(x, y, text, size, rgb):
    color(d, gc, rgb)
    for ch in text:
        for row, bits in enumerate(bytes.fromhex(glyphs[ch])):
            for col in range(5):
                if bits & (16 >> col):
                    fill(d, win, gc, x+col*size, y+row*size, size, size)
        x += 6*size


states = [False]*3


def draw(seconds):
    rect(300, 224, 112, 16, mint)
    label(300, 296, 'KIRIN   PANEL TEST', 12, ink)
    label(300, 444, '2160 X 1440    UBUNTU 24', 6, muted)
    for n, text in enumerate(('SPACE', 'MOVE', 'CLICK')):
        x = 300+532*n
        rect(x, 604, 496, 292, card)
        rect(x, 604, 496, 10, mint if states[n] else muted)
        label(x+54, 676, text, 10, ink)
        label(x+54, 800, 'OK' if states[n] else 'WAIT', 6, mint if states[n] else muted)
    label(300, 1060, 'ESC TO EXIT', 7, ink)
    label(1440, 1060, 'AUTO', 7, muted)
    rect(1640, 1044, 240, 90, bg)
    label(1660, 1060, f'{seconds:02} S', 7, mint)
    flush(d)


draw(int(sys.argv[1]))
im = call('GetImage', P, P, L, I, I, U, U, L, I)(d, win, 280, 210, 160, 60, 0xffffffff, 2)
pixel = call('GetPixel', L, P, I, I)
if not im or pixel(im, 0, 0) != bg or pixel(im, 30, 20) != mint:
    raise SystemExit('pixel readback')
call('DestroyImage', I, P)(im)
fd = call('ConnectionNumber', I, P)(d)
pending = call('Pending', I, P)
next_event = call('NextEvent', I, P, P)
lookup = call('LookupKeysym', L, P, I)
event = (L*24)()
deadline = time.monotonic()+int(sys.argv[1])
last = None
reason = 'TIMEOUT'
while time.monotonic() < deadline:
    for _ in range(64):
        if not pending(d):
            break
        next_event(d, event)
        kind = event[0] & 0xffffffff
        if kind == 2:
            key = lookup(event, 0)
            if key == 0xff1b:
                reason = 'ESC'
                break
            if key == 0x20:
                states[0] = True
        elif kind == 6:
            states[1] = True
        elif kind == 4:
            states[2] = True
        elif kind == 12:
            last = None
    if reason == 'ESC':
        break
    current = (max(0, math.ceil(deadline-time.monotonic())), *states)
    if current != last:
        draw(current[0])
        last = current
    if not pending(d):
        select.select([fd], [], [], .1)
call('FreeGC', I, P, P)(d, gc)
call('DestroyWindow', I, P, L)(d, win)
call('CloseDisplay', I, P)(d)
print('pixels OK  space %d  move %d  click %d  %s' % (*states, reason))
