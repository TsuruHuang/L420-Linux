"""Create a new synthetic L420 GPT and stage the preview file. Offline VM only."""
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

from lab import build, home_check, noble_check, vm
from lab.build import check
from scripts.jammy_media import ROOT, digest

EXTRA = 3072
MEDIA = ROOT/'export-im0pskxj'/'jammy.squashfs'
PIN = (1375035392, '2d01d53f1bbdab392e58fd3874a35029b728898e4f6722485785eded7d726621')


def config(folder, extra=EXTRA):
    parts = [[(s + (extra if s > 9 else 0))*2048,
              (n + (extra if s == 9 else 0))*2048] for _, s, n in vm.PARTS]
    return dict(home_check.SPEC, anchor=int((folder/'anchor').read_text()), parts=parts,
                bytes=PIN[0],sha256=PIN[1])


def seed(persistent=False):
    extra = 12288 if persistent else EXTRA
    noble_check.verified_assets()
    check(MEDIA.resolve() == MEDIA and (MEDIA.stat().st_size,digest(MEDIA)) == PIN, 'preview changed')
    folder = Path(tempfile.mkdtemp(dir=build.CACHE, prefix='jammy-'))
    print(folder.name, flush=True)
    disk = folder/'preview.raw'
    parts = vm.create_disk(disk, extra_data_mib=extra)
    vm.fixture(disk, folder, extra_data_mib=extra)
    with disk.open('r+b') as f:
        f.seek(parts[6][1]*vm.MIB+1036)
        f.write(uuid.UUID(home_check.SPEC['swap']).bytes)
        f.seek(parts[6][1]*vm.MIB+4086)
        f.write(b'SWAPSPACE2')
    body = home_check.seed()
    body = body[body.rindex(b'#!/bin/dash'):].split(b'f=/host/root/')[0]
    body = body.replace(b'402653184',str(parts[4][2]*vm.MIB).encode())
    body = body.replace(b'test "$(stat -c %i /host/root)" = 12', b"stat -c 'LAB-ANCHOR=%i' /host/root")
    body += b"""
test "$(blockdev --getro /dev/vdb)" = 1
echo old-system >/host/root/.kirin-ubuntu-v1/system.img
echo old-home >/host/root/.kirin-ubuntu-v1/home.img
mkdir -m 700 /host/root/.kirin-jammy-ram
umask 077
dd if=/dev/vdb of=/host/root/.kirin-jammy-ram/jammy.squashfs bs=1M
sync
umount /host
e2fsck -fn /dev/vda5
echo JAMMY-SEEDED
reboot -f
"""
    if persistent:
        body = body.replace(b'sync\numount /host',b"""mkdir -m 700 /host/root/.kirin-jammy-v1
file=/host/root/.kirin-jammy-v1/desktop.img
fallocate -l 8G "$file"
mke2fs -q -t ext4 -b 4096 -m 1 -O ^metadata_csum_seed,^orphan_file -E nodiscard,lazy_itable_init=0,lazy_journal_init=0 "$file"
echo "LAB-VOLUME=$(blkid -p -s UUID -o value "$file")"
sync
umount /host""")
    c = build.Cpio()
    c.add('seed',body)
    c.add('TRAILER!!!',mode=0)
    (folder/'lab.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
    cmd = noble_check.command(False, True, True)
    cmd[cmd.index('-append')+1] = 'console=ttyAMA0 loglevel=4 noresume kirin_home_lab rdinit=/seed'
    cmd[cmd.index('-drive')+1] = 'file=preview.raw,if=none,format=raw,id=target'
    cmd += ['-drive',f'file={MEDIA},if=none,format=raw,id=media,readonly=on',
            '-device','virtio-blk-pci,drive=media']
    subprocess.run(cmd,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,timeout=300,check=True)
    log=(folder/'console.log').read_bytes()
    check(b'JAMMY-SEEDED' in log,log[-500:])
    anchor, = re.findall(rb'^LAB-ANCHOR=(\d+)\s*$',log,re.M)
    (folder/'anchor').write_bytes(anchor)
    if persistent:
        volume, = re.findall(rb'^LAB-VOLUME=([a-f0-9-]{36})\s*$',log,re.M)
        (folder/'volume').write_bytes(volume)
    check([[s*2048,n*2048] for _,s,n in parts] == config(folder,extra)['parts'],'lab geometry')
    (folder/'sha256').write_text(digest(disk))
    print('Seed ready',folder.name,flush=True)
    return folder


if __name__ == '__main__':
    seed()
