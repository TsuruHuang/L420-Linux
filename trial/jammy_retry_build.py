"""Independent recovery overlay for the verified LAN lease preview."""
from hashlib import sha256
from pathlib import Path
from trial import jammy_lease_build as previous
from trial.system_build import replace

FLAGS, pack = previous.FLAGS, previous.pack


def parts(cfg,base):
    entry,files = previous.parts(cfg,base)
    src = files['radio.py'][1]
    retry = Path(__file__).with_name('jammy_retry.py').read_bytes().replace(b'\r\n',b'\n')
    src = replace(src,src[src.index(b'def prepare():'):src.index(b'WANT = HERE/')],retry+b'\n\n')
    src = replace(src,src[src.index(b'    if startup:'):src.index(b'    online = False')],
                  b'    problem = ensure_client()\n    if problem:\n        return problem\n')
    compile(src,'retry-radio','exec')
    files['radio.py'] = (0o600,src)
    stats = 'payload/usr/local/lib/kirin/stats.py'
    files[stats] = (0o644,replace(files[stats][1],b"W[1-8]",b"W[1-9]"))
    return entry,files


def signature(cfg,base):
    public = dict(cfg, data='',swap='',anchor=0,disk='',parts=[])
    return sha256(FLAGS.encode()+pack(*parts(public,base))).hexdigest()
