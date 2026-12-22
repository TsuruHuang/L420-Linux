"""Eleventh RAM entry, preserving the ten confirmed entries and shared base."""
from functools import lru_cache
from getpass import getpass
from hashlib import sha256
import json
import re
import shlex
import sys

from lab.build import LAB, check
from scripts import jammy_ram_host as ram, jammy_lease_host as previous, trial_host as host
from trial import jammy_retry_build as variant
from trial.system_build import replace

BASELINE = '0bc46fa759c9ea21f9442d6385d752da97b61659a2289b0b0defe4cd12992cce'


def menu(old):
    check(sha256(old).hexdigest()==BASELINE and old.count(b'menuentry ')==10 and old.endswith(b'\n'),
          'expected reviewed ten entries')
    entry = old[old.rindex(b'menuentry '):]
    entry = replace(entry, b'Ubuntu 22.04 LAN Lease RAM', b'Ubuntu 22.04 WiFi Retry RAM')
    entry = replace(entry, b"'kirin-lease'", b"'kirin-retry'")
    entry = replace(entry, b'/kirin-lease.gz', b'/kirin-retry.gz')
    check(variant.FLAGS.encode() in entry and b' noresume ' in entry and
          b'initrd /kirin-ubuntu-net.gz /kirin-retry.gz' in entry and
          14336<len(old+entry)<16384, 'WiFi retry entry')
    return old+entry


def program(source):
    source = replace(source, 'kirin-lease.gz', 'kirin-retry.gz', 2)
    source = replace(source, "data.count(b'menuentry ')==10", "data.count(b'menuentry ')==11")
    source = replace(source, 'len(new) < 14336', 'len(new) < 16384')
    source = replace(source, "13312<after['size']<14336", "14336<after['size']<16384")
    check(len(shlex.quote(source))<7600, 'command length')
    compile(source, 'lease-menu', 'exec')
    return source


@lru_cache(maxsize=1)
def candidate(folder):
    plan = ram.plan
    prior, _, old = previous.prepare(folder)
    updated = menu(old)
    data = json.loads(plan.system_host.MANIFEST.read_text())['device']
    cfg = dict(data, bytes=plan.shape.PIN[0], sha256=plan.shape.PIN[1])
    base = plan.preview.native.system.home.base()
    proof = variant.signature(cfg, base)
    archive = variant.pack(*variant.parts(cfg, base))
    keep = dict(prior['keep'])
    record = json.loads((LAB.parent/'evidence/jammy-lease.json').read_text())['hardware']['operations'][-1]
    check(record['mode']=='verify' and prior['image']==record['image'] and
          prior['menu']==record['menu'] and keep['kirin-ubuntu-net.gz']==sha256(base).hexdigest(),
          'previous preview mismatch')
    keep['kirin-lease.gz'] = prior['image']['sha256']
    info = dict(stock=prior['stock'],keep=keep,before=prior['menu'],image=plan.previous.describe(archive),
                menu=plan.previous.describe(updated))
    check(1000<len(archive)<500000 and len(json.dumps(info))<8100, 'descriptor')
    return info, archive, updated, proof


def prepare(folder):
    info, archive, updated, proof = candidate(folder)
    record = json.loads((LAB.parent/'evidence/jammy-retry.json').read_text())
    check(record['signature']==proof and record['vm']['passed']==['normal','restart','geometry','swap','anchor','digest']
          and record['vm']['unchanged'] and record['vm']['vendor_protocol']
          and record['vm']['isolated_dhcp'] and record['vm']['rejected_foreign_lease']
          and record['vm']['late_control_reused'] and record['vm']['exited_client_replaced']
          and info['menu']==record['menu'] and info['image']==record['image'], 'simulation or plan mismatch')
    return info, archive, updated


def main():
    from scripts import jammy_retry_host as canonical
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    host.remote_program('jammy-retry')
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
        host.operate(target,secret,'verify',folder,'jammy-lease')
    if mode!='remove':
        ram.transfer(target,secret,'check',info['before' if mode=='install' else 'menu']['sha256'])
    host.operate(target,secret,mode,folder,'jammy-retry')
    if mode!='verify':
        host.operate(target,secret,'verify',folder,'jammy-lease' if mode=='remove' else 'jammy-retry')


if __name__ == '__main__':
    main()
