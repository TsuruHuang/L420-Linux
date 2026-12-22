"""Synthetic L420 partition geometry, local signed media and two enrolled fixture disks only."""
from pathlib import Path
import subprocess as sp
import tempfile
import uuid

from lab import build, home_check, vm, noble_check
from scripts import noble_media as media

EXTRA = 12288


def spec(folder):
    parts = [[(s + (EXTRA if s > 9 else 0))*2048,
              (n + (EXTRA if s == 9 else 0))*2048] for _, s, n in vm.PARTS]
    anchor = folder/'anchor'
    return dict(home_check.SPEC, anchor=int(anchor.read_text()) if anchor.exists() else 12,
                parts=parts, size=3072*vm.MIB, system_size=8192*vm.MIB,
                system='44444444-2222-4333-8444-555555555555')


def seed():
    noble_check.verified_assets()
    media.signed()
    for name in media.LAYERS:
        media.verify(name, media.CACHE/name)
    folder = Path(tempfile.mkdtemp(dir=build.CACHE, prefix='l420-'))
    print(folder.name, flush=True)
    target = folder/'seed.raw'
    parts = vm.create_disk(target, extra_data_mib=EXTRA)
    build.check([[s*2048,n*2048] for _,s,n in parts] == spec(folder)['parts'], 'fixture layout')
    vm.fixture(target, folder, extra_data_mib=EXTRA)
    with target.open('r+b') as f:
        f.seek(parts[6][1]*vm.MIB + 1036)
        f.write(uuid.UUID(spec(folder)['swap']).bytes)
        f.seek(parts[6][1]*vm.MIB + 4086)
        f.write(b'SWAPSPACE2')
    raw = home_check.seed(1024, system=True)
    at = raw.rindex(b'#!/bin/dash')
    body = raw[at:].split(b'reboot -f')[0]
    body = body.replace(b'1476395008',str(parts[4][2]*vm.MIB).encode())
    body = body.replace(b'128M',b'3072M').replace(b'1024M',b'8192M')
    body = body.replace(b'test "$(stat -c %i /host/root)" = 12', b"stat -c 'LAB-ANCHOR=%i' /host/root")
    body = body.split(b'umount /host')[0] + b"""
mount -t ext4 -o loop "$f" /stage
mkdir -p /stage/etc/kirin
echo 44444444-2222-4333-8444-555555555555 >/stage/etc/kirin/system-id
echo protected >/stage/legacy
umount /stage
f=/host/root/.kirin-ubuntu-v1/home.img
mount -t ext4 -o loop "$f" /stage
cd /stage
mkdir .kirin-noble-source
test "$(blockdev --getro /dev/vdb)" = 1
test "$(blockdev --getro /dev/vdc)" = 1
dd if=/dev/vdb of=.kirin-noble-source/minimal.squashfs bs=1M
dd if=/dev/vdc of=.kirin-noble-source/minimal.zh.squashfs bs=1M
echo earlier >prior-document
/bin/busybox chown -R 1000:1000 .kirin-noble-source prior-document
cd /
umount /stage
fallocate -l 3072M "$f"
umount /host
echo L420-SEEDED
reboot -f
"""
    c = build.Cpio()
    c.add('seed',body.replace(b'set -eu',b'set -eux'))
    c.add('TRAILER!!!',mode=0)
    (folder/'seed.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
    cmd = [build.QEMU, '-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','4',
           '-m','4096','-no-user-config','-nodefaults','-nic','none','-monitor','none',
           '-serial','stdio','-display','none','-no-reboot','-kernel',build.CACHE/'generic.kernel',
           '-initrd','seed.cpio','-append','console=ttyAMA0 panic=1 loglevel=4 noresume kirin_home_lab rdinit=/seed']
    for i,path in enumerate([target,*[media.CACHE/n for n in media.LAYERS]]):
        cmd += ['-drive',f'file={path},if=none,format=raw,id=d{i}'+(',readonly=on' if i else ''),
                '-device',f'virtio-blk-pci,drive=d{i},discard=off,write-zeroes=off']
    out=sp.run(cmd,cwd=folder,capture_output=True,timeout=550)
    (folder/'seed.log').write_bytes(out.stdout+out.stderr)
    build.check(out.returncode==0 and b'L420-SEEDED' in out.stdout,'seed failed')
    import re
    anchor, = re.findall(rb'^LAB-ANCHOR=(\d+)\s*$',out.stdout,re.M)
    (folder/'anchor').write_bytes(anchor)
    print('Seed ready',flush=True)


if __name__=='__main__':
    seed()
