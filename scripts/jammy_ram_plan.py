"""Windows-only plan. Build and inspect the sixth entry without an SSH or reboot action."""
from hashlib import sha256
import json

from lab import build, jammy_shape as shape
from lab.build import check
from scripts import jammy_host as previous, system_host
from scripts.jammy_media import digest
from trial import jammy_ram_build as preview
from trial.system_build import replace

BASELINE = '50df1e05aafb7badeaf47d35947677e0b249943b02afddbc06f940d7da5e94a2'


def menu(old):
    check(sha256(old).hexdigest() == BASELINE and old.endswith(b'\n') and old.count(b'menuentry ')==5,
          'reviewed five-entry menu required')
    entry = old[old.rindex(b'menuentry '):]
    for before,after in ((b'Ubuntu 22.04 Service Check RAM', b'Ubuntu 22.04 Desktop RAM'),
                         (b"'kirin-jammy'",b"'kirin-jammy-ram'"),
                         (previous.jammy.FLAGS.encode(),preview.FLAGS.encode()),
                         (b'initrd /kirin-jammy.gz',b'initrd /kirin-ubuntu-net.gz /kirin-jammy-ram.gz')):
        entry = replace(entry,before,after)
    check(len(old+entry)<9216 and entry.count(b'initrd ') == 1 and b' noresume ' in entry
          and not any(s in entry for s in (b'resume=',b'kirin_noble',b'kirin_system',b'kirin_watch',
                                            b'kirin_qemu',b'jammy_l420_lab',b'systemd.unit=')), 'preview flags')
    return old+entry


def candidate(folder):
    check(shape.MEDIA.resolve()==shape.MEDIA and
          (shape.MEDIA.stat().st_size,digest(shape.MEDIA))==shape.PIN, 'modified preview')
    data = json.loads(system_host.MANIFEST.read_text())['device']
    check(data['disk']=='sdd' and data['parts']==preview.native.system.home.PARTS, 'L420 layout')
    cfg = dict(data,bytes=shape.PIN[0],sha256=shape.PIN[1])
    base = preview.native.system.home.base()
    proof = preview.signature(cfg,base)
    archive = preview.pack(*preview.parts(cfg,base))
    prior,_,four = previous.previous.prepare(folder)
    old = previous.menu(four)
    updated = menu(old)
    keep = dict(prior['keep'])
    keep['kirin-watch.gz'] = prior['image']['sha256']
    record = json.loads((build.LAB.parent/'evidence/jammy.json').read_text())['uos']['operations'][1]
    check(record['mode']=='verify' and previous.describe(old)==record['menu'], 'old menu')
    keep['kirin-jammy.gz'] = record['image']['sha256']
    check(keep['kirin-ubuntu-net.gz']==sha256(base).hexdigest(), 'shared radio')
    info = dict(stock=prior['stock'],keep=keep,before=record['menu'],image=previous.describe(archive),
                menu=previous.describe(updated))
    check(1000<len(archive)<500000 and len(json.dumps(info))<8100,'size')
    return info,archive,updated,proof


if __name__ == '__main__':
    backup, = [p.parent for p in previous.host.LOGS.glob('*-stock/boot.dpapi')]
    info,_,_,proof = candidate(backup)
    print('PREVIEW PLAN ONLY',info['image']['size'],info['menu']['size'],proof)
