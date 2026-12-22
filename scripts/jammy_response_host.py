"""Plan or control one independent diagnostic entry, without copying the media again."""
from functools import lru_cache
from getpass import getpass
from hashlib import sha256
import json
import re
import shlex
import sys

from lab import build
from lab.build import check
from scripts import jammy_ram_host as previous, trial_host as host
from trial import jammy_check_build as variant
from trial.system_build import replace

BASELINE = 'fe57c9533e529eedcb0ec0be84b54e38adcf316f4bbcb9bfcc461e99ff82aa9b'


def menu(old):
    check(sha256(old).hexdigest() == BASELINE and old.count(b'menuentry ') == 6
          and old.endswith(b'\n'), 'expected reviewed six entries')
    entry = old[old.rindex(b'menuentry '):]
    for a, b in ((b'Ubuntu 22.04 Desktop RAM', b'Ubuntu 22.04 Response RAM'),
                 (b"'kirin-jammy-ram'", b"'kirin-response'"),
                 (b'/kirin-jammy-ram.gz', b'/kirin-response.gz')):
        entry = replace(entry, a, b)
    check(variant.FLAGS.encode() in entry and b' noresume ' in entry and
          b'initrd /kirin-ubuntu-net.gz /kirin-response.gz' in entry and
          9216 < len(old+entry) < 10240, 'diagnostic menu')
    return old+entry


def program(source):
    source = replace(source, 'kirin-jammy-ram.gz', 'kirin-response.gz', 2)
    source = replace(source, "data.count(b'menuentry ')==6", "data.count(b'menuentry ')==7")
    source = replace(source, 'len(new) < 9216', 'len(new) < 10240')
    source = replace(source, "8192<after['size']<9216", "9216<after['size']<10240")
    check(len(shlex.quote(source)) < 7600, 'command length')
    compile(source, 'response-menu', 'exec')
    return source


@lru_cache(maxsize=1)
def candidate(folder):
    plan = previous.plan
    prior, _, old = previous.prepare(folder)
    updated = menu(old)
    data = json.loads(plan.system_host.MANIFEST.read_text())['device']
    cfg = dict(data, bytes=plan.shape.PIN[0], sha256=plan.shape.PIN[1])
    base = variant.original.native.system.home.base()
    proof = variant.signature(cfg, base)
    archive = variant.pack(*variant.parts(cfg, base))
    keep = dict(prior['keep'])
    record = json.loads((build.LAB.parent/'evidence/jammy-ram.json').read_text())['uos_stage']['operations'][-1]
    check(record['mode']=='verify' and prior['image']==record['image'] and
          prior['menu']==record['menu'] and keep['kirin-ubuntu-net.gz']==sha256(base).hexdigest(),
          'original preview mismatch')
    keep['kirin-jammy-ram.gz'] = prior['image']['sha256']
    info = dict(stock=prior['stock'],keep=keep,before=prior['menu'],image=plan.previous.describe(archive),
                menu=plan.previous.describe(updated))
    check(1000<len(archive)<500000 and len(json.dumps(info))<8100, 'descriptor')
    return info, archive, updated, proof


def prepare(folder):
    info, archive, updated, proof = candidate(folder)
    record = json.loads((build.LAB.parent/'evidence/jammy-response.json').read_text())
    check(record['signature']==proof and record['vm']['passed']==['normal','geometry','swap','anchor','digest']
          and record['vm']['unchanged'] and info['menu']==record['menu'] and info['image']==record['image'],
          'simulation or plan mismatch')
    return info, archive, updated


def main():
    from scripts import jammy_response_host as canonical
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    host.remote_program('jammy-response')
    if sys.argv[1:]==['plan']:
        info,_,_,proof = canonical.candidate(folder)
        print(json.dumps(dict(signature=proof,menu=info['menu'],image=info['image'])))
        return
    check(len(sys.argv)==3 and sys.argv[1] in ('install','verify','remove') and sys.stdin.isatty()
          and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',sys.argv[2]), 'mode and UOS target')
    mode, target = sys.argv[1:]
    info,_,_ = canonical.prepare(folder)
    secret = getpass('UOS SSH (hidden): ')
    if mode=='install':
        host.operate(target,secret,'verify',folder,'jammy-ram')
    if mode!='remove':
        previous.transfer(target,secret,'check',info['before' if mode=='install' else 'menu']['sha256'])
    host.operate(target,secret,mode,folder,'jammy-response')
    if mode!='verify':
        host.operate(target,secret,'verify',folder,'jammy-ram' if mode=='remove' else 'jammy-response')


if __name__ == '__main__':
    main()
