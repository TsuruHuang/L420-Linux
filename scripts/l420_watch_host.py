"""Quarantine only the failed fourth entry. Never reboot or open an Ubuntu volume."""
import argparse
from functools import lru_cache
import getpass
import json
import re
import shlex
import sys

from lab import build
from lab.build import check
from scripts import l420_host as prior, trial_host as host
from scripts.collect import digest
from trial import l420_watch_build as watch

MENU='79b629ed3d6aba98fd14ce71b676dfc3f8c9386eb67e48cf49212384d972ff27'


def menu(old):
    check(digest(old)==MENU and old.count(b'menuentry ')==4,'reviewed menu')
    pos=old.rindex(b'menuentry ')
    entry=old[pos:]
    for a,b in ((b'Ubuntu 24.04 Desktop',b'Ubuntu Service Check RAM'),
                (b"'kirin-noble'",b"'kirin-watch'"),
                (prior.native.FLAGS.encode(),watch.FLAGS.encode()),
                (b'/kirin-noble.gz',b'/kirin-watch.gz')):
        entry=prior.native.system.replace(entry,a,b)
    check(b'/kirin-ubuntu-net.gz' in entry and b' noresume ' in entry and
          not any(word in entry for word in (b'kirin_home',b'kirin_system',b'resume=',b'kirin_remote',
                                             b'kirin_noble',b'kirin_qemu')),'diskless boot')
    return pos,old[:pos]+entry


def program(source):
    check(source.count('kirin-noble.gz')==2,'path')
    source=source.replace('kirin-noble.gz','kirin-watch.gz')
    for a,b in (("data.startswith(MENU.read_bytes())","data[:spec['pos']]==MENU.read_bytes()[:spec['pos']]"),
                ("old=MENU.read_bytes()[:before['size']]","old=MENU.read_bytes()[:spec['pos']]+spec['tail'].encode()")):
        check(source.count(a)==1,'guard')
        source=source.replace(a,b)
    check(len(shlex.quote(source))<7600,'command length')
    compile(source,'quarantine','exec')
    return source


@lru_cache(maxsize=1)
def prepare(folder):
    check((build.CACHE/'l420-watch.txt').read_text()==watch.signature(),'rehearsal')
    base,_,old=prior.prepare(folder)
    pos,data=menu(old)
    keep=dict(base['keep'])
    keep['kirin-noble.gz']=base['image']['sha256']
    blob=watch.addon()
    desc=prior.previous.station.describe
    info=dict(stock=base['stock'],keep=keep,before=base['menu'],image=desc(blob),menu=desc(data),
              pos=pos,tail=old[pos:].decode())
    check(1000<len(blob)<32000 and 2000<len(data)<8192 and len(json.dumps(info))<8100,'sizes')
    return info,blob,data


def main():
    from scripts import l420_watch_host as canonical
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('mode',choices=['install','verify'])
    opts=parser.parse_args()
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',opts.target),'target')
    folder,=[d.parent for d in host.LOGS.glob('*-stock/boot.dpapi')]
    info,_,_=canonical.prepare(folder)
    host.remote_program('noble-watch')
    print('RAM observer and menu bytes',info['image']['size'],info['menu']['size'])
    secret=getpass.getpass('UOS SSH (hidden): ')
    if opts.mode=='install':
        host.operate(opts.target,secret,'verify',folder,'noble')
        host.operate(opts.target,secret,'install',folder,'noble-watch')
    host.operate(opts.target,secret,'verify',folder,'noble-watch')
    print('Stock, previous attachments and RAM observer verified.')


if __name__=='__main__':
    main()
