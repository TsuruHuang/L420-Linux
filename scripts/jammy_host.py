"""Append one independent Jammy RAM check. No reboot, volume mount or change to the default."""
import argparse
from functools import lru_cache
import getpass
from hashlib import sha256
import json
import re
import shlex
import sys

from lab.build import check
from scripts import l420_watch_host as previous, trial_host as host
from scripts.collect import digest
from scripts.gnome_host import describe
from trial import jammy_watch as jammy
from trial.system_build import replace

BASELINE = '53c33dce079867c6af6b554e1c58e0f93223be5b1fbed66885e2f026a4d968db'


def menu(old):
    check(digest(old) == BASELINE and old.endswith(b'\n') and old.count(b'menuentry ') == 4,
          'expected reviewed four-entry menu')
    entry = old[old.rindex(b'menuentry '):]
    for a, b in ((b'Ubuntu Service Check RAM', b'Ubuntu 22.04 Service Check RAM'),
                 (b"'kirin-watch'", b"'kirin-jammy'"),
                 (jammy.watch.FLAGS.encode(), jammy.FLAGS.encode()),
                 (b'initrd /kirin-ubuntu-net.gz /kirin-watch.gz', b'initrd /kirin-jammy.gz')):
        entry = replace(entry, a, b)
    check(len(old + entry) < 8192 and entry.count(b'initrd ') == 1 and b' noresume ' in entry
          and not any(k in entry for k in (b'resume=', b'kirin_noble', b'kirin_system', b'kirin_home',
                                           b'kirin_remote', b'kirin_qemu', b'kirin-ubuntu-net')),
          'Jammy memory-only boot')
    return old + entry


def program(source):
    source = replace(source, 'kirin-station.gz', 'kirin-jammy.gz', 2)
    source = replace(source, "data.count(b'menuentry ')==3", "data.count(b'menuentry ')==5")
    source = replace(source, '256*1024*1024', '512*1024*1024')
    source = replace(source, 'station changed', 'Jammy changed')
    check(len(shlex.quote(source)) < 7600, 'command length')
    compile(source, 'jammy-menu', 'exec')
    return source


@lru_cache(maxsize=1)
def prepare(folder):
    base, _, old = previous.prepare(folder)
    data = menu(old)
    blob = jammy.image()
    proof = (jammy.media.ROOT/'watch-verified.txt').read_text(encoding='ascii')
    check(sha256(jammy.FLAGS.encode() + blob).hexdigest() == proof, 'four VM cases required')
    keep = dict(base['keep'])
    keep['kirin-watch.gz'] = base['image']['sha256']
    info = dict(stock=base['stock'], keep=keep, before=base['menu'], image=describe(blob),
                menu=describe(data))
    check(100000000 < len(blob) < 220000000 and len(json.dumps(info)) < 8100, 'descriptor')
    return info, blob, data


def main():
    from scripts import jammy_host as canonical
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['plan', 'install', 'verify', 'remove'])
    parser.add_argument('target', nargs='?')
    opts = parser.parse_args()
    folder, = [d.parent for d in host.LOGS.glob('*-stock/boot.dpapi')]
    info, _, _ = canonical.prepare(folder)
    host.remote_program('jammy-watch')
    print('Jammy RAM and menu bytes', info['image']['size'], info['menu']['size'], flush=True)
    if opts.mode == 'plan':
        return
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',
                                             opts.target or ''), 'target')
    secret = getpass.getpass('UOS SSH (hidden): ')
    if opts.mode == 'install':
        host.operate(opts.target, secret, 'verify', folder, 'noble-watch')
    host.operate(opts.target, secret, opts.mode, folder, 'jammy-watch')
    if opts.mode != 'verify':
        profile = 'noble-watch' if opts.mode == 'remove' else 'jammy-watch'
        host.operate(opts.target, secret, 'verify', folder, profile)


if __name__ == '__main__':
    main()
