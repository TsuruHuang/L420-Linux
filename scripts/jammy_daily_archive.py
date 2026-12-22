"""Rebuild only verified project attachments on Windows and seal independent rollback copies."""
import json
import win32crypt

from lab.build import check
from scripts import jammy_close_host as previous, trial_host as host
from scripts.collect import digest

CACHE = previous.prev.CACHE/'daily-backup'
OLD = 'bf2af56a0819eaded850c1554399c99aef635cf63ef1840853cf2687fdd2dbb0'
MANIFEST = 'e560d781f254498dbd6a0a2d3e450a9e4cffa54762d6c836e42b411c7276ffe3'
RETIRE = {
    'kirin-watch.gz':'noble-watch', 'kirin-jammy.gz':'jammy-watch',
    'kirin-jammy-ram.gz':'jammy-ram', 'kirin-response.gz':'jammy-response',
    'kirin-audio-wifi.gz':'jammy-fix', 'kirin-early-wifi.gz':'jammy-ready',
    'kirin-lease.gz':'jammy-lease', 'kirin-disk.gz':'jammy-disk', 'kirin-close.gz':'jammy-close',
}


def seal(name, content, expected):
    check(digest(content)==expected, 'old bytes differ')
    path = CACHE/(name+'.dpapi')
    if not path.exists():
        blob = win32crypt.CryptProtectData(content,'Kirin desktop rollback',None,None,None,1)
        with path.open('xb') as f:
            f.write(blob)
    check(unseal(name,expected)==content,'backup readback')


def unseal(name, expected):
    raw = win32crypt.CryptUnprotectData((CACHE/(name+'.dpapi')).read_bytes(),None,None,None,1)[1]
    check(digest(raw)==expected, 'backup changed')
    return raw


def archive(folder):
    info, _, old = previous.prepare(folder)
    check(info['menu']['sha256']==OLD and old.count(b'menuentry ')==13, 'old menu')
    CACHE.mkdir(exist_ok=True)
    seal('custom.cfg',old,OLD)
    hashes = dict(info['keep'])
    hashes['kirin-close.gz'] = info['image']['sha256']
    for name, profile in RETIRE.items():
        _, data, _ = host.prepare_trial(folder,profile)
        seal(name,data,hashes[name])
        print('Archive checked',name,len(data),flush=True)
    raw = json.dumps(dict(stock=info['stock'], hashes=hashes), sort_keys=True).encode()
    seal('manifest',raw,MANIFEST)
    print('Archive verified',digest(raw),flush=True)


if __name__=='__main__':
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    archive(folder)
