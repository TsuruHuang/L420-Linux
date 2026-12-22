"""Build a second initrd for the verified offline Terminal. No installed image changes."""
import gzip
import json
import stat
from pathlib import Path

from lab.build import Cpio, check
from scripts import display_stage as stage
from scripts.collect import digest
from trial.build import CACHE, HERE, TERMINAL_FLAGS

FLAGS = TERMINAL_FLAGS + ' kirin_panel rdinit=/panel-init'
DUMMY = 'xserver-xorg-video-dummy'
PROOF = stage.CACHE / 'panel-tested.json'


def base():
    raw = (CACHE/'terminal/kirin-ubuntu-ram.gz').read_bytes()
    check(digest(raw) == json.loads((HERE.parent/'evidence/terminal.json').read_text())['image_sha256'],
          'offline terminal changed')
    return raw


def package(records, name):
    item = records[name]
    data = (stage.CACHE/Path(item['Filename']).name).read_bytes()
    check(digest(data) == item['SHA256'], 'package changed')
    return data


def entry():
    early = (HERE/'early.sh').read_bytes().split(b'if [ "$terminal" = 1 ]; then')[0]
    return early + b"""
test "$terminal" = 1
grep -qw kirin_panel /proc/cmdline
mkdir /newroot/panel
for file in /*.deb /panel.py /window.py /panel.conf; do
    cat "$file" > "/newroot/panel$file"
done
trap - EXIT
exec switch_root /newroot /usr/bin/python3 -ISBu /panel/panel.py
"""


def addon(records):
    check(set(records) == set(stage.PACKAGES), 'package list')
    c = Cpio()
    for name in sorted(set(records) - {DUMMY}):
        c.add(name+'.deb', package(records, name), stat.S_IFREG | 0o600)
    for name in ('panel.py', 'window.py', 'panel.conf'):
        c.add(name, (HERE/name).read_bytes(), stat.S_IFREG | 0o644)
    c.add('panel-init', entry())
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, mtime=0)
