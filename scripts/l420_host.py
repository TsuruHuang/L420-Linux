"""Add a fourth menu entry after the linked GNOME desktop. No reboot or disk mounts."""
import argparse
from functools import lru_cache
import getpass
import json
import re
import shlex
import sys

from lab import build
from lab.build import check
from scripts import reserve_host as previous, system_host, inspect_boot, trial_host as host
from scripts.collect import digest
from trial import l420_build as native, reserve_build


def menu(old):
    check(old.endswith(b'\n') and old.count(b'menuentry ')==3,'menu baseline')
    entry = old[old.rindex(b'menuentry '):]
    for before,after in ((b'Ubuntu 24.04 GNOME Desktop',b'Ubuntu 24.04 Desktop'),
                         (b"'kirin-station'",b"'kirin-noble'"),
                         (reserve_build.FLAGS.encode(),native.FLAGS.encode()),
                         (b'/kirin-station.gz /kirin-reserve.gz',b'/kirin-noble.gz')):
        entry = native.system.replace(entry,before,after)
    check(len(old+entry)<8192 and b'/kirin-ubuntu-net.gz' in entry and
          b' noresume ' in entry and b' rdinit=/noble-init' in entry and not any(
          x in entry for x in (b'resume=',b'kirin_station',b'systemd.unit=',b'kirin_qemu')),'boot flags')
    return old+entry


def program(source):
    check(source.count('kirin-station.gz')==2,'menu operation')
    source=source.replace('kirin-station.gz','kirin-noble.gz')
    for a,b in (("100000000<image['size']<250000000","1000<image['size']<500000"),
                ("data.count(b'menuentry ')==3","data.count(b'menuentry ')==4")):
        check(source.count(a)==1,'size or count guard')
        source=source.replace(a,b)
    check(len(shlex.quote(source))<7600,'remote command length')
    compile(source,'uos','exec')
    return source


def candidate(folder):
    info,_,old=previous.prepare(folder)
    keep=dict(info['keep'])
    keep['kirin-reserve.gz']=info['image']['sha256']
    cfg=json.loads(system_host.MANIFEST.read_text())['device']
    data=menu(old)
    image=native.addon(cfg,native.system.home.base())
    describe=previous.station.describe
    check(digest(old)==info['menu']['sha256'] and 1000<len(image)<500000,'existing entry')
    return dict(stock=info['stock'],keep=keep,before=info['menu'],image=describe(image),
                menu=describe(data)),image,data


@lru_cache(maxsize=1)
def prepare(folder):
    check((build.CACHE/'l420-tested.txt').read_text()==native.signature(native.system.home.base()),
          'native desktop rehearsal required')
    return candidate(folder)


def volumes(run):
    from scripts.volume_inspect import inspect
    def checked(command):
        response=run(command)
        check(b'KIRIN-DATA 0 0 1' in response.splitlines(),'power or holder')
        for kind in (b'home',b'system'):
            check(b'KIRIN-STATUS '+kind+b' 1 0 0 1 0' in response.splitlines(),'disk state')
        return response
    inspect(checked)


def main():
    from scripts import l420_host as canonical
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('action',choices=['install','verify','remove'])
    opts=parser.parse_args()
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',opts.target),'target')
    folder,=[d.parent for d in host.LOGS.glob('*-stock/boot.dpapi')]
    canonical.prepare(folder)
    host.remote_program('noble')
    secret=getpass.getpass('UOS SSH (hidden): ')
    if opts.action=='install':
        host.operate(opts.target,secret,'verify',folder,'reserve')
        volumes(inspect_boot.command_runner(opts.target,secret))
    host.operate(opts.target,secret,opts.action,folder,'noble')
    if opts.action!='verify':
        host.operate(opts.target,secret,'verify',folder,'reserve' if opts.action=='remove' else 'noble')
    print('Stock and menu verified.',flush=True)


if __name__=='__main__':
    main()
