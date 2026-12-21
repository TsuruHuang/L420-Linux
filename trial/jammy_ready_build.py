"""Start the vendor client early and use standard Ubuntu RAM-only shutdown."""
from hashlib import sha256
from trial import jammy_fix_build as previous
from trial.system_build import replace

FLAGS, pack = previous.FLAGS, previous.pack


def parts(cfg, base):
    entry, files = previous.parts(cfg, base)
    src = files['radio.py'][1]
    ready = (previous.HERE/'jammy_ready.py').read_bytes().replace(b'\r\n', b'\n')
    src = replace(src, src[src.index(b'def connect('):src.index(b'def accept_requests(')], ready+b'\n\n')
    src = replace(src, b"        status('Local wifi command ready')\n", b'')
    # Do not signal the parent until the early vendor client has answered or timed out.
    src = replace(src, b"    status('wlan0 up')", b"    status('wlan0 up')\n    prepare()")
    compile(src, 'ready-radio', 'exec')
    files['radio.py'] = (0o600, src)
    # The verified source has already been unmounted. No writable OS disk or
    # swap is present. Let systemd-shutdown finish without exec in the old root.
    del files['shutdown']
    name = 'payload/usr/local/lib/kirin/stats.py'
    stats = replace(files[name][1], b'/run/initramfs/shutdown', b'/run/initramfs/radio.py')
    compile(stats, name, 'exec')
    files[name] = (0o644, stats)
    return entry, files


def signature(cfg, base):
    public = dict(cfg, data='', swap='', anchor=0, disk='', parts=[])
    return sha256(FLAGS.encode()+pack(*parts(public, base))).hexdigest()
