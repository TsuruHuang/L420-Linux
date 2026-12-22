"""Prove systemd can return control to RAM and close both disposable loop devices."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess as sp
import tempfile

from lab import build, noble_check, run, vm


SERVICE = b"""#!/bin/sh
set -eu
grep -qw noble_storage_lab /proc/cmdline
test "$(readlink /proc/1/exe)" = /usr/lib/systemd/systemd
test "$(wc -l </proc/swaps)" -eq 1
test "$(findmnt -nro SOURCE -M /)" = '/dev/loop0[/.desktop]'
test "$(findmnt -nro SOURCE -M /home)" = /dev/loop1
test -x /run/initramfs/shutdown
if grep -qw first_boot /proc/cmdline; then
    echo system-sample >/etc/test-installed
    echo home-sample >/home/test-document
    echo STORAGE-WRITTEN
else
    test "$(cat /etc/test-installed)" = system-sample
    test "$(cat /home/test-document)" = home-sample
    echo STORAGE-READBACK
fi
systemctl --no-block poweroff
"""


def initrd():
    noble_check.verified_assets()
    payload = build.Cpio()
    for name, src in [('storage-init', 'noble_storage.sh'), ('shutdown', 'noble_shutdown.sh')]:
        payload.add(name, (build.LAB/src).read_bytes().replace(b'\r\n', b'\n'))
    payload.add('service', SERVICE)
    payload.add('TRAILER!!!', mode=0)
    return (build.CACHE/'generic.cpio').read_bytes() + payload.raw


def boot(folder, disk, first):
    vm.fixture(disk, folder)
    name = 'write' if first else 'read'
    flags = ('console=ttyAMA0 panic=1 loglevel=4 noble_storage_lab noresume rdinit=/storage-init '
             'systemd.unit=lab.target systemd.gpt_auto=0 fstab=no' + (' first_boot' if first else ''))
    args = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
            '-smp', '2', '-m', '1024', '-no-user-config', '-nodefaults', '-nic', 'none',
            '-monitor', 'none', '-serial', 'stdio', '-display', 'none', '-no-reboot',
            '-kernel', build.CACHE/'generic.kernel', '-initrd', 'storage.cpio', '-append', flags,
            '-trace', 'enable=virtio_blk_handle_*,file='+name+'.trace',
            '-drive', 'file=storage.raw,if=none,format=raw,id=lab',
            '-device', 'virtio-blk-device,drive=lab,discard=off,write-zeroes=off']
    log = folder/(name+'.log')
    with log.open('wb') as out:
        sp.run(args, cwd=folder, stdin=sp.DEVNULL, stdout=out, stderr=sp.STDOUT, timeout=145, check=True)
    data = log.read_bytes()
    for marker in (b'STORAGE-HANDOFF', b'STORAGE-WRITTEN' if first else b'STORAGE-READBACK',
                   b'STORAGE-RETURN poweroff', b'STORAGE-CLEAN'):
        build.check(marker in data and b'LAB-FAILED' not in data and b'Kernel panic' not in data, marker)
    counts = run.traffic(folder/(name+'.trace'))
    build.check(counts['total_write'] == counts['data_write'] > 0 and not counts['swap_read'], 'protected I/O')
    print('Passed', name, counts, flush=True)


def main():
    payload = initrd()
    record = json.loads((build.LAB.parent/'evidence/phase2.json').read_text())
    build.check(sha256((build.CACHE/'root.tar').read_bytes()).hexdigest() ==
                record['payloads']['root.tar'], 'fixture root')
    folder = Path(tempfile.mkdtemp(dir=build.CACHE, prefix='noble-'))
    print(folder.name, flush=True)
    disk = folder/'storage.raw'
    vm.create_disk(disk)
    build.check(vm.vm(folder, disk, 'seed', 'seed', kind='generic')['result'] == 'seeded', 'storage seed')
    (folder/'storage.cpio').write_bytes(payload)
    for first in (True, False):
        boot(folder, disk, first)


if __name__ == '__main__':
    main()
