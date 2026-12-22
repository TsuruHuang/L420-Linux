"""Two offline ARM64 boots with a disposable 48 GiB volume. No hardware targets."""
import hashlib
import json
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

from lab import build
from lab.build import check

SIZE = 48 << 30
TAG = b'JAMMY-LAB-ONLY'


def seed(folder):
    import msvcrt
    import win32file
    check(folder.resolve() == folder and folder.parent == build.CACHE
          and folder.name.startswith('factory22-'), 'lab directory')
    target = folder/'blank.raw'
    with target.open('xb') as f:
        win32file.DeviceIoControl(msvcrt.get_osfhandle(f.fileno()), 0x900c4, None, 0)
        check(target.stat().st_file_attributes & stat.FILE_ATTRIBUTE_SPARSE_FILE, 'NTFS sparse file')
        f.write(TAG)
        # Seeking past the end leaves an NTFS hole. Windows truncate may fill it.
        f.seek(SIZE-1)
        f.write(b'\0')
    return target


def boot(target, media=None):
    folder = target.parent
    check(folder.parent == build.CACHE and folder.name.startswith('factory22-')
          and target == folder/'blank.raw' and target.resolve() == target
          and target.is_file() and target.stat().st_nlink == 1
          and target.stat().st_size == SIZE, 'lab volume')
    with target.open('rb') as f:
        check((f.read(len(TAG)) == TAG) == (media is not None), 'wrong stage')
    phase = 'create' if media else 'verify'
    drive = 'file=blank.raw,format=raw,if=none,id=root,discard=off'
    cmd = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
           '-smp', '4', '-m', '2048', '-display', 'none', '-no-user-config', '-nodefaults',
           '-nic', 'none', '-monitor', 'none', '-serial', 'stdio', '-no-reboot',
           '-kernel', build.CACHE/'generic.kernel', '-initrd', 'ram.cpio',
           '-append', 'console=ttyAMA0 panic=1 loglevel=4 noresume jammy_lab_'+phase+' rdinit=/factory22',
           '-drive', drive if media else drive+',readonly=on',
           '-device', 'virtio-blk-device,drive=root,logical_block_size=4096,physical_block_size=4096']
    if media:
        # ARM virt enumerates these virtio-mmio slots in reverse order.
        cmd[-4:-4] = ['-drive', 'file='+str(media)+',format=raw,if=none,id=source,readonly=on',
                '-device', 'virtio-blk-device,drive=source']
    run = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, timeout=600)
    check(run.returncode == 0 and b'JAMMY-FACTORY-PASS' in run.stdout and
          b'Kernel panic' not in run.stdout, run.stdout.split(b'Kernel panic')[0][-3800:])
    print(phase, 'passed', flush=True)


ORIGINAL = (1375035392, '2d01d53f1bbdab392e58fd3874a35029b728898e4f6722485785eded7d726621')


def verify_media(media, expected=ORIGINAL):
    media = media.absolute()
    check(media.resolve() == media and media.is_relative_to(build.inputs.REF/'jammy')
          and media.name == 'jammy.squashfs' and ',' not in str(media) and media.is_file()
          and media.stat().st_size == expected[0], 'desktop input')
    with media.open('rb') as f:
        check(hashlib.file_digest(f, 'sha256').hexdigest() == expected[1], 'image hash')
    pins = json.loads((build.LAB.parent/'evidence/phase2.json').read_bytes())['payloads']
    for name in ('generic.kernel', 'generic.cpio'):
        check(hashlib.sha256((build.CACHE/name).read_bytes()).hexdigest() == pins[name], name)
    check(shutil.disk_usage(build.CACHE).free > SIZE + (1 << 30), 'temporary disk capacity')
    return media


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path, help='verified Jammy squashfs under references/jammy')
    run(parser.parse_args().image)


def run(image, expected=ORIGINAL):
    media = verify_media(image, expected)
    layer = build.Cpio()
    script = (build.LAB/'factory_jammy.sh').read_bytes().replace(b'\r\n', b'\n')
    size = str(ORIGINAL[0]).encode()
    check(script.count(size) == 1, 'lab source size guard')
    layer.add('factory22', script.replace(size, str(media.stat().st_size).encode()))
    layer.add('TRAILER!!!', mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='factory22-') as tmp:
        target = seed(Path(tmp))
        (target.parent/'ram.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+layer.raw)
        boot(target, media)
        boot(target)


if __name__ == '__main__':
    main()
