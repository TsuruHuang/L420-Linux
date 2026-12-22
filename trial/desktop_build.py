"""RAM-only desktop extension. Reuse the pinned Network, Panel and Panel KMS archives."""
import gzip
import io
import json
from pathlib import Path
import stat
import tarfile

from lab.build import Cpio, check
from scripts import boot_archive, desktop_stage as stage, vendor_radio as vendor
from scripts.collect import digest
from trial import home_build, panel_build, panel_kms
from trial.build import HERE, CACHE, TERMINAL_FLAGS

FLAGS = TERMINAL_FLAGS+' kirin_desktop rdinit=/desktop-init'
PROOF = stage.CACHE/'tested.json'
FILES = ['desktop.py', 'desk_app.py', 'desk.jwmrc', 'desk_shell', 'desk_terminal', 'network.py']


def bases():
    network = home_build.base()
    layers = (network, panel_build.addon(panel_build.stage.stage()), panel_kms.addon())
    record = json.loads((HERE.parent/'evidence/display.json').read_text())['kms_trial']
    check(record['hardware']['window_visible'] and digest(layers[1]) == record['lab']['addon']
          and digest(layers[2]) == record['lab']['kms'], 'panel KMS baseline')
    pos = (CACHE/'wired/kirin-ubuntu-ram.gz').stat().st_size
    contents = boot_archive.members(network[pos:])[1]
    firmware = json.loads((HERE.parent/'evidence/hi1105.json').read_text())['files']
    with tarfile.open(fileobj=io.BytesIO(contents['network.tar'][1])) as archive:
        for path, sha in firmware.items():
            check(digest(contents[path][1]) == digest(archive.extractfile(path).read()) == sha,
                  'Hi1105 firmware mismatch')
        for path, sha in vendor.HISI.items():
            check(digest(archive.extractfile('opt/kirin-wifi/'+path.split('/')[-1]).read()) == sha,
                  'wireless client mismatch')
    return layers


def entry():
    early = (HERE/'early.sh').read_bytes().split(b'if [ "$terminal" = 1 ]; then')[0]
    return early+b"""
test "$terminal" = 1
grep -qw kirin_desktop /proc/cmdline
# Only extract the local controller, firmware and the vendor wireless stack.
tar --numeric-owner -xpf /network.tar -C /newroot --exclude=usr/sbin --exclude=usr/local --exclude=etc/kirin/authorized_keys --exclude=etc/kirin/ssh-local.conf
mkdir /newroot/panel
for file in /*.deb /panel.py /panel.conf /desktop.py /desk_app.py /desk_shell /desk_terminal /desk.jwmrc /network.py; do
    cat "$file" > "/newroot/panel$file"
done
cat /desk_dns > /newroot/usr/local/sbin/kirin-dns
trap - EXIT
exec switch_root /newroot /usr/bin/python3 -ISBu /panel/desktop.py
"""


def addon(records):
    check(set(records) == set(stage.PACKAGES), 'desktop packages')
    c = Cpio()
    for name, rec in sorted(records.items()):
        data = (stage.CACHE/Path(rec['Filename']).name).read_bytes()
        check(digest(data) == rec['SHA256'] and name not in panel_build.stage.PACKAGES, 'package changed')
        c.add(name+'.deb', data, stat.S_IFREG | 0o600)
    for name in FILES:
        c.add(name, (HERE/name).read_bytes(), stat.S_IFREG | 0o644)
    c.add('desk_dns', (HERE/'dns.py').read_bytes().replace(b'kirin_ethernet', b'kirin_desktop'))
    c.add('desktop-init', entry())
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, compresslevel=1, mtime=0)
