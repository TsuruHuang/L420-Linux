"""Resolve the official desktop inside Jammy's own APT. No guest network."""
import io
from datetime import datetime, timezone
import lzma
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

from lab import build, noble_check, remote
from lab.build import check
from scripts import jammy_archive as archive, jammy_media as media


def base_disk(folder, offline=False):
    indexes = archive.indexes(offline)
    path = folder/'base.tar'
    with path.open('xb') as out:
        subprocess.run([build.CACHE/'7z.exe', 'x', '-so', media.verified(media.BASE)], stdout=out, check=True)
    with tarfile.open(path, 'a') as tar:
        prefix = 'var/lib/apt/lists/ports.ubuntu.com_ubuntu-ports_dists_'
        for suite, component, source in indexes:
            def add(name, data):
                item = tarfile.TarInfo(prefix+suite+'_'+name)
                item.size = len(data)
                tar.addfile(item, io.BytesIO(data))
            if component == 'main':
                add('InRelease', (source.parent/'InRelease').read_bytes())
            add(component+'_binary-arm64_Packages', lzma.decompress(source.read_bytes()))
    check(path.stat().st_size % 512 == 0, 'tar media alignment')


def command(plan=True):
    cmd = noble_check.command(False, installed=not plan)
    if plan:
        cmd = cmd[:cmd.index('-drive')]
    else:
        cmd = cmd[:cmd.index('-drive', cmd.index('-drive')+1)]
    arg = cmd.index('-append')+1
    cmd[arg] = cmd[arg].replace('rdinit=/noble_init.sh', 'jammy_apt_lab rdinit=/jammy-apt')
    if plan:
        cmd[arg] += ' plan_only'
    for name in (['base'] if plan else ['base', 'packages']):
        cmd += ['-drive', f'file={name}.tar,if=none,format=raw,id={name},readonly=on',
                '-device', 'virtio-blk-pci,drive='+name]
    return cmd


def script(name):
    return (build.LAB/name).read_bytes().replace(b'\r\n', b'\n')


def storage():
    src = script('noble_install.sh')
    return (src[:src.index(b'    mount --bind /stage/.desktop')] +
            b'    unpack /dev/vdb /stage/.desktop\nfi\n' +
            src[src.index(b'mount --bind /stage/.desktop /newroot\n'):])


def fixture(plan=True, recheck=False):
    noble_check.verified_assets()
    c = build.Cpio()
    c.add('lab-clock', datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S').encode())
    c.add('jammy-apt', script('jammy_apt.sh'))
    if recheck:
        c.add('install-test', script('jammy_recheck.sh'))
        finish = script('jammy_install.sh').split(b'cd /\nsync\n', 1)[1]
        check(b'e2fsck -fn' in finish, 'expected volume checks')
        c.add('finish', b'cd /\nsync\n'+finish)
    elif not plan:
        c.add('install-test', storage())
        c.add('install-packages', script('jammy_install.sh'))
        c.add('shutdown', script('noble_shutdown.sh'))
    c.add('TRAILER!!!', mode=0)
    return (build.CACHE/'generic.cpio').read_bytes() + c.raw


def plan():
    folder = Path(tempfile.mkdtemp(dir=media.ROOT, prefix='apt-'))
    print(folder.name, flush=True)
    base_disk(folder)
    log = folder/'console.log'
    log.touch()
    (folder/'lab.cpio').write_bytes(fixture())
    with subprocess.Popen(command(), cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) as vm:
        try:
            remote.wait_for(vm, log, b'JAMMY-BASE', 200)
            print('APT resolver running', flush=True)
            remote.wait_for(vm, log, b'JAMMY-PLAN', 200)
            check(vm.wait(timeout=40) == 0, 'shutdown')
            print('PLAN OK', folder.name)
        finally:
            if vm.poll() is None:
                vm.kill()
                vm.wait()
    return folder


def recheck_copy(source):
    # Interrupted after APT finished. Reopen only a private VM copy, never the source.
    check(source.resolve().parent == media.ROOT.resolve() and source.name.startswith('build-'),
          'not a lab build')
    disk = source/'target.raw'
    raw = (source/'console.log').read_bytes()
    check(b'JAMMY-INSTALLED' in raw and b'LAB-FAILED' in raw and disk.is_file()
          and not disk.is_symlink() and disk.stat().st_size == 9 * 1024**3, 'unexpected state')
    folder = Path(tempfile.mkdtemp(dir=media.ROOT, prefix='build-recheck-'))
    print(folder.name, flush=True)
    shutil.copyfile(disk, folder/'target.raw')
    cmd = noble_check.command(False, True, True)
    i = cmd.index('-append')+1
    cmd[i] = cmd[i].replace('rdinit=/noble_init.sh', 'jammy_apt_lab jammy_copy rdinit=/jammy-apt')
    (folder/'lab.cpio').write_bytes(fixture(False, True))
    log = folder/'console.log'
    log.touch()
    with subprocess.Popen(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) as vm:
        try:
            remote.wait_for(vm, log, b'JAMMY-BUILD-CLEAN', 400)
            check(vm.wait(timeout=40) == 0 and b'JAMMY-AUDIT-OK' in log.read_bytes(), 'copy checks')
            print('Verified', folder.name, flush=True)
        finally:
            if vm.poll() is None:
                vm.kill()
                vm.wait()
    return folder


def install(resolution):
    check(resolution.resolve().parent == media.ROOT.resolve() and resolution.name.startswith('apt-'),
          'expected a local plan')
    log = (resolution/'console.log').read_text(encoding='utf8', errors='replace')
    packages = archive.resolve(log)
    archive.download(packages)
    return install_packages(packages)


def stage_media(folder, packages, record=None):
    base_disk(folder, offline=record is not None)
    with tarfile.open(folder/'packages.tar', 'x') as tar:
        for name, (size, sha, _) in sorted(packages.items()):
            data = (archive.CACHE/'debs'/name).read_bytes()
            check(len(data) == size and build.sha256(data).hexdigest() == sha, name)
            item = tarfile.TarInfo(name)
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))
    if record:
        for name, field in [('packages.tar', 'packages_tar_sha256'), ('base.tar', 'base_tar_with_lists_sha256')]:
            check(media.digest(folder/name) == record[field], name)


def install_packages(packages, record=None):
    folder = Path(tempfile.mkdtemp(dir=media.ROOT, prefix='build-'))
    print('Building', folder.name, flush=True)
    stage_media(folder, packages, record)
    with (folder/'target.raw').open('xb') as out:
        out.write(b'NOBLE-LAB-ONLY-DISK')
        out.truncate(9 * 1024**3)
    (folder/'lab.cpio').write_bytes(fixture(False))
    log = folder/'console.log'
    log.touch()
    with subprocess.Popen(command(False), cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) as vm:
        try:
            for marker, limit in [('UNPACK', 600), ('INSTALL', 300), ('INSTALLED', 7200), ('BUILD-CLEAN', 360)]:
                remote.wait_for(vm, log, ('JAMMY-'+marker+'\n').encode(), limit)
                print(marker, flush=True)
            check(vm.wait(timeout=40) == 0, 'installer shutdown')
        finally:
            if vm.poll() is None:
                vm.kill()
                vm.wait()
    print('Installed', folder.name, flush=True)
    return folder


if __name__ == '__main__':
    if sys.argv[1:] == ['plan']:
        plan()
    elif sys.argv[1:] == ['build']:
        install(plan())
    elif len(sys.argv) == 3 and sys.argv[1] == 'build':
        install(media.ROOT/sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == 'recheck-copy':
        recheck_copy(media.ROOT/sys.argv[2])
    else:
        raise SystemExit('expected plan or build [apt-folder]')
