"""Boot Canonical's default Ubuntu Desktop in RAM or on a disposable ARM64 fixture."""
from scripts import archive_zstd as zstd
from hashlib import sha256
import json
from pathlib import Path
import secrets
import stat
import string
import subprocess as sp
import sys
import tempfile
import time

from lab import build, remote
from scripts import noble_media as media


def verified_assets():
    record = json.loads((build.LAB.parent/'evidence/phase2.json').read_text())
    for name in ('generic.kernel', 'generic.cpio'):
        build.check(sha256((build.CACHE/name).read_bytes()).hexdigest() == record['payloads'][name], name)
    inputs = (build.CACHE/'inputs.json').read_bytes()
    build.check(sha256(inputs).hexdigest() == record['inputs_sha256'], 'package index')
    pkg = 'linux-modules-' + build.KERNELS['generic']
    build.check(sha256((build.DEBS/(pkg+'.deb')).read_bytes()).hexdigest() ==
                json.loads(inputs)['packages'][pkg]['SHA256'], 'display driver')
    return pkg


def fixture(password, installed=False):
    payload = build.Cpio()
    with build.deb(verified_assets()) as archive:
        for driver in ('virtio_dma_buf', 'virtio-gpu', 'virtio_input', 'binfmt_misc'):
            payload.add(driver+'.ko', zstd.decompress(build.get(archive, driver+'.ko.zst')))
    for name in ('noble_init.sh', 'noble_check.sh'):
        payload.add(name, (build.LAB/name).read_bytes().replace(b'\r\n', b'\n'))
    if installed:
        for name, src in [('install-test', 'noble_install.sh'), ('shutdown', 'noble_shutdown.sh')]:
            payload.add(name, (build.LAB/src).read_bytes().replace(b'\r\n', b'\n'))
    payload.add('lab-login', ('labuser:'+password+'\n').encode(), stat.S_IFREG | 0o600)
    payload.add('TRAILER!!!', mode=0)
    return (build.CACHE/'generic.cpio').read_bytes() + payload.raw


def command(seat, installed=False, readback=False):
    build.check(not (seat and installed or readback and not installed), 'invalid guest mode')
    flags = ('console=ttyAMA0 panic=1 loglevel=4 noresume systemd.gpt_auto=0 '
             'systemd.mask=serial-getty@ttyAMA0.service noble_desktop_lab rdinit=/noble_init.sh')
    if installed:
        flags += ' noble_storage_lab ' + ('readback' if readback else 'first_boot')
    cmd = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max', '-smp', '4',
           '-m', '5120', '-no-user-config', '-nodefaults', '-nic', 'none', '-monitor', 'stdio',
           '-display', 'none', '-no-reboot', '-serial', 'file:console.log',
           '-device', 'virtio-gpu-pci,xres=1280,yres=800', '-device', 'virtio-keyboard-pci',
           '-device', 'virtio-tablet-pci', '-kernel', build.CACHE/'generic.kernel',
           '-initrd', 'lab.cpio', '-append', flags + (' seat_only' if seat else '')]
    if installed:
        cmd += ['-drive', 'file=target.raw,if=none,format=raw,id=target',
                '-device', 'virtio-blk-pci,drive=target,discard=off,write-zeroes=off']
    if not seat and not readback:
        for name, label in zip(media.LAYERS, ('base', 'zh'), strict=True):
            cmd += ['-drive', f'file=../{name},if=none,format=raw,id={label},readonly=on',
                    '-device', 'virtio-blk-pci,drive='+label]
    return cmd


def graphical(data):
    # Reject QEMU's "Display output is not active", black frames and plain text.
    fields = data.split(b'\n', 3)
    if len(fields) != 4 or fields[0] != b'P6' or fields[2] != b'255':
        return False
    width, height = map(int, fields[1].split())
    pixels = fields[3]
    return (width >= 800 and height >= 600 and len(pixels) == width*height*3 and
            len(set(pixels)) > 64 and len(set(zip(pixels[::39], pixels[1::39], pixels[2::39]))) > 64)


def run(seat=False, installed=False):
    if not seat:
        media.signed()
        for name in media.LAYERS:
            media.verify(name, media.CACHE/name)
    folder = Path(tempfile.mkdtemp(prefix='test-', dir=media.CACHE))
    print('VM', folder.name, flush=True)
    password = ''.join(secrets.choice(string.ascii_lowercase) for _ in range(14))
    if installed:
        with (folder/'target.raw').open('xb') as target:
            target.write(b'NOBLE-LAB-ONLY-DISK')
            target.truncate(9 * 1024**3)
    boot(folder, password, seat, installed, False)
    if installed:
        for name in ('console.log', 'greeter.ppm', 'desktop.ppm'):
            (folder/name).rename(folder/('first-'+name))
        boot(folder, password, seat, installed, True)


def boot(folder, password, seat, installed, readback):
    if installed:
        target = folder/'target.raw'
        build.check(folder.resolve().parent == media.CACHE.resolve() and target.is_file()
                    and not target.is_symlink() and target.stat().st_nlink == 1
                    and target.stat().st_size == 9 * 1024**3, 'invalid disposable disk')
    log = folder/'console.log'
    log.touch()
    initrd = folder/'lab.cpio'
    initrd.write_bytes(fixture(password, installed))
    with sp.Popen(command(seat, installed, readback), cwd=folder, stdin=sp.PIPE, stdout=sp.DEVNULL) as proc:
        def send(line):
            proc.stdin.write((line+'\n').encode())
            proc.stdin.flush()

        def wait(marker, seconds=180):
            remote.wait_for(proc, log, marker.encode(), seconds)
            print(marker, flush=True)

        def screen(name):
            out = folder/(name+'.ppm')
            send('screendump '+out.name)
            time.sleep(2)
            return out.exists() and graphical(out.read_bytes())

        try:
            wait('NOBLE-VIRTUAL-SEAT', 75)
            initrd.unlink()
            if not seat:
                if readback:
                    wait('NOBLE-READBACK')
                else:
                    wait('NOBLE-LAYERS')
                    if installed:
                        wait('NOBLE-COPY')
                        wait('NOBLE-COPIED', 1800)
                    wait('NOBLE-HANDOFF')
                wait('NOBLE-SYSTEMD', 360)
                wait('NOBLE-GREETER', 360)
                for _ in range(40):
                    time.sleep(4)
                    if screen('greeter'):
                        time.sleep(8)
                        if screen('greeter'):
                            break
                    build.check(proc.poll() is None, 'guest terminated during login')
                else:
                    raise RuntimeError('greeter never painted')
                print('Login screen rendered', flush=True)
                send('sendkey ret')
                time.sleep(10)
                screen('prompt')
                for ch in password:
                    send('sendkey '+ch)
                    time.sleep(.34)
                send('sendkey ret')
                wait('NOBLE-USER', 350)
                time.sleep(22)
                build.check(screen('desktop'), 'desktop rendering')
                if not installed:
                    for label in ('files', 'settings'):
                        wait('NOBLE-'+label.upper(), 235)
                        time.sleep(26)
                        build.check(screen(label), label+' window')
                    wait('NOBLE-LOCKED-WORKER-ACTIVE', 160)
                    time.sleep(8)
                    screen('lock')
                wait('NOBLE-POWERDOWN', 100)
                if installed:
                    wait('STORAGE-CLEAN', 220)
            build.check(proc.wait(timeout=140) == 0, 'guest exit')
            raw = log.read_bytes()
            build.check(not any(x in raw for x in (b'Kernel panic', b'LAB-FAILED')), 'guest failure')
            if not seat:
                for screen in ('greeter', 'desktop'):
                    data = (folder/(screen+'.ppm')).read_bytes()
                    build.check(graphical(data), screen)
            print('Passed', folder.name)
        except Exception:
            if proc.poll() is None:
                send('screendump diagnostic.ppm')
                time.sleep(2)
            raise
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            initrd.unlink(missing_ok=True)


if __name__ == '__main__':
    if sys.argv[1:] not in ([], ['--seat'], ['--installed']):
        raise SystemExit('expected --seat, --installed or no arguments')
    run('--seat' in sys.argv, '--installed' in sys.argv)
