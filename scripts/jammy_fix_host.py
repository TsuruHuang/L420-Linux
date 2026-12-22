"""Append or retract the standalone Jammy audio and Wi-Fi test. Never reboot."""
from functools import lru_cache
from getpass import getpass
from hashlib import sha256
import json
import re
import shlex
import sys

from lab import build
from lab.build import check
from scripts import jammy_response_host as previous, trial_host as host
from trial import jammy_fix_build as variant
from trial.system_build import replace

BASELINE = '60cdc06d5f65a1d3d496a1a168f8f8e5c45562c0296676f551a9cf1c74488896'


def menu(old):
    check(sha256(old).hexdigest() == BASELINE and old.count(b'menuentry ') == 7
          and old.endswith(b'\n'), 'expected reviewed seven entries')
    entry = old[old.rindex(b'menuentry '):]
    for a, b in ((b'Ubuntu 22.04 Response RAM', b'Ubuntu 22.04 Audio WiFi RAM'),
                 (b"'kirin-response'", b"'kirin-audio-wifi'"),
                 (b'/kirin-response.gz', b'/kirin-audio-wifi.gz')):
        entry = replace(entry, a, b)
    check(variant.FLAGS.encode() in entry and b' noresume ' in entry and
          b'initrd /kirin-ubuntu-net.gz /kirin-audio-wifi.gz' in entry and
          10240 < len(old+entry) < 12288, 'test menu')
    return old+entry


def program(source):
    source = replace(source, 'kirin-response.gz', 'kirin-audio-wifi.gz', 2)
    source = replace(source, "data.count(b'menuentry ')==7", "data.count(b'menuentry ')==8")
    source = replace(source, 'len(new) < 10240', 'len(new) < 12288')
    source = replace(source, "9216<after['size']<10240", "10240<after['size']<12288")
    check(len(shlex.quote(source)) < 7600, 'command length')
    compile(source, 'audio-wifi-menu', 'exec')
    return source


@lru_cache(maxsize=1)
def candidate(folder):
    plan = previous.previous.plan
    prior, _, old = previous.prepare(folder)
    updated = menu(old)
    data = json.loads(plan.system_host.MANIFEST.read_text())['device']
    cfg = dict(data, bytes=plan.shape.PIN[0], sha256=plan.shape.PIN[1])
    base = plan.preview.native.system.home.base()
    proof = variant.signature(cfg, base)
    archive = variant.pack(*variant.parts(cfg, base))
    keep = dict(prior['keep'])
    record = json.loads((build.LAB.parent/'evidence/jammy-response.json').read_text())['hardware']['operations'][-1]
    check(record['mode']=='verify' and prior['image']==record['image'] and
          prior['menu']==record['menu'] and keep['kirin-ubuntu-net.gz']==sha256(base).hexdigest(),
          'original preview mismatch')
    keep['kirin-response.gz'] = prior['image']['sha256']
    info = dict(stock=prior['stock'],keep=keep,before=prior['menu'],image=plan.previous.describe(archive),
                menu=plan.previous.describe(updated))
    check(1000<len(archive)<500000 and len(json.dumps(info))<8100, 'descriptor')
    return info, archive, updated, proof


def prepare(folder):
    info, archive, updated, proof = candidate(folder)
    record = json.loads((build.LAB.parent/'evidence/jammy-fix.json').read_text())
    check(record['signature']==proof and record['vm']['passed']==['normal','geometry','swap','anchor','digest']
          and record['vm']['unchanged'] and record['vm']['audio'] and record['vm']['protocol']
          and record['vm'].get('restart_enter') is True
          and info['menu']==record['menu'] and info['image']==record['image'], 'simulation or plan mismatch')
    return info, archive, updated


def main():
    from scripts import jammy_fix_host as canonical
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    host.remote_program('jammy-fix')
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
        host.operate(target,secret,'verify',folder,'jammy-response')
    if mode!='remove':
        previous.previous.transfer(target,secret,'check',info['before' if mode=='install' else 'menu']['sha256'])
    host.operate(target,secret,mode,folder,'jammy-fix')
    if mode!='verify':
        host.operate(target,secret,'verify',folder,'jammy-response' if mode=='remove' else 'jammy-fix')


if __name__ == '__main__':
    main()
