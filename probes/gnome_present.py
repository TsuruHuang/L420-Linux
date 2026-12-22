"""Read X Present refresh notifications only. No pixel access or display changes."""
import ctypes as c
import json
import os
from pathlib import Path
import signal
import statistics
import struct
import time


def summary(samples):
    if len(samples) < 2:
        raise ValueError('insufficient samples')
    pairs = list(zip(samples, samples[1:]))
    gaps = [b[0] - a[0] for a, b in pairs]
    if min(gaps) < 1:
        raise ValueError('non-increasing counter')
    values = [(b[1] - a[1])/1000 for a, b in pairs]
    return dict(intervals=len(gaps), missed_counters=sum(n - 1 for n in gaps),
                median_ms=round(statistics.median(values), 3),
                min_ms=round(min(values), 3), max_ms=round(max(values), 3),
                wall_ms=round((samples[-1][2] - samples[0][2])*1000, 1))


class Iterator(c.Structure):
    _fields_ = [('root', c.POINTER(c.c_uint32)), ('remaining', c.c_int), ('index', c.c_int)]


class Cookie(c.Structure):
    _fields_ = [('sequence', c.c_uint)]


def measure():
    x = c.CDLL('libxcb.so.1')
    present = c.CDLL('libxcb-present.so.0')
    ptr, u32, u64 = c.c_void_p, c.c_uint32, c.c_uint64

    def bind(func, result, *args):
        func.restype = result
        func.argtypes = args
        return func

    free = bind(c.CDLL(None).free, None, ptr)
    close = bind(x.xcb_disconnect, None, ptr)
    fetch = bind(x.xcb_wait_for_event, ptr, ptr)
    flush = bind(x.xcb_flush, c.c_int, ptr)
    select = bind(present.xcb_present_select_input, Cookie, ptr, u32, u32, u32)
    request = bind(present.xcb_present_notify_msc, Cookie, ptr, u32, u32, u64, u64, u64)
    conn = bind(x.xcb_connect, ptr, c.c_char_p, ptr)(None, None)
    if not conn:
        raise RuntimeError('no connection')
    try:
        if bind(x.xcb_connection_has_error, c.c_int, ptr)(conn):
            raise RuntimeError('display unavailable')
        setup = bind(x.xcb_get_setup, ptr, ptr)(conn)
        screens = bind(x.xcb_setup_roots_iterator, Iterator, ptr)(setup)
        if screens.remaining != 1:
            raise RuntimeError('expected one X screen')
        root = screens.root[0]
        eid = bind(x.xcb_generate_id, u32, ptr)(conn)
        select(conn, eid, root, 2)  # PresentCompleteNotifyMask
        samples = []
        target = 0
        for serial in range(1, 123):
            request(conn, root, serial, target, 0, 0)
            if flush(conn) <= 0:
                raise RuntimeError('flush failed')
            event = fetch(conn)
            if not event:
                raise RuntimeError('no event')
            try:
                # XCB packed event includes full_sequence between UST and MSC.
                if c.c_ubyte.from_address(event).value != 35 or u32.from_address(event + 4).value != 2:
                    raise RuntimeError('unexpected event')
                fields = struct.unpack('=8xHBBIIIQ4xQ', c.string_at(event, 44))
                kind, detail, _, owner, window, token, ust, msc = fields
                if (kind, detail, owner, window, token) != (1, 1, eid, root, serial):
                    raise RuntimeError('unexpected Present notification')
                samples.append((msc, ust, time.monotonic()))
                target = msc + 1
            finally:
                free(event)
        return summary(samples[1:])
    finally:
        close(conn)


if __name__ == '__main__':
    if (os.getuid() != 1000 or os.environ.get('DISPLAY') != ':7' or
            'kirin_gnome' not in Path('/proc/cmdline').read_text().split()):
        raise SystemExit('GNOME RAM only')
    signal.alarm(8)
    print(json.dumps(measure()))
