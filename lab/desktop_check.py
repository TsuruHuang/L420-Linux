"""QEMU ARM64 local console only. No storage, host directory, guest network or SSH."""
import gzip
import json
from pathlib import Path
import subprocess as sp
import tempfile
from lab import build, panel_dtb, remote
from scripts.collect import digest
from trial import desktop_build as desk


def fixture():
    support = (build.LAB/'panel_guest.py').read_bytes()
    support = support[:support.index(b'def inject(')] + support[support.index(b'def test_console('):support.index(b'def main():')]
    c = build.Cpio()
    c.add('desktop-lab.py', support+(build.LAB/'desktop_guest.py').read_bytes())
    hook = b'exec switch_root /newroot /usr/bin/python3 -ISBu /panel/desktop.py'
    build.check(desk.entry().count(hook) == 1, 'desktop lab hook')
    c.add('desktop-init', desk.entry().replace(hook, b"""cat /desktop-lab.py > /newroot/lab.py
exec switch_root /newroot /usr/bin/python3 -ISBu /lab.py"""))
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, mtime=0)


def report(bases, addon):
    return dict(layers=list(map(digest, bases)), desktop=digest(addon), fixture=digest(fixture()),
                packages=len(desk.stage.PACKAGES), disk=False, nic=False, screen=[2160,1440],
                xterm_uid=1000, notes=True, vendor_version='2.9', synthetic_wifi_request=True,
                tty1_after=['logout','missing_manager'])


def main():
    bases = desk.bases()
    addon = desk.addon(desk.stage.stage())
    kernel = build.CACHE/'generic.kernel'
    build.check(digest(kernel.read_bytes()) == json.loads(
        (remote.ROOT/'evidence/phase2.json').read_text())['payloads'][kernel.name], 'kernel')
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='desktop-') as d:
        folder = Path(d)
        (folder/'lab.gz').write_bytes(b''.join(bases)+addon+fixture())
        log = folder/'console'
        log.touch()
        args = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
                '-smp', '2', '-m', '3072', '-display', 'none', '-no-user-config', '-nodefaults',
                '-monitor', 'stdio', '-serial', 'file:console', '-nic', 'none', '-no-reboot',
                '-kernel', kernel, '-initrd', 'lab.gz', '-append', 'console=ttyAMA0 loglevel=4 '+desk.FLAGS]
        dump = args.copy()
        dump[2] += ',dumpdtb=virt.dtb'
        sp.run(dump, cwd=folder, stdin=sp.DEVNULL, stdout=sp.DEVNULL, timeout=12, check=True)
        (folder/'panel.dtb').write_bytes(panel_dtb.framebuffer((folder/'virt.dtb').read_bytes()))
        args.extend(['-dtb', 'panel.dtb'])
        with (folder/'monitor').open('wb') as out, sp.Popen(args, cwd=folder, stdin=sp.PIPE,
                                                          stdout=out, stderr=sp.STDOUT) as vm:
            try:
                remote.wait_for(vm, log, b'DESK-SCREEN', 185)
                vm.stdin.write(b'pmemsave 0xfc000000 12441600 screen.raw\n')
                vm.stdin.flush()
                remote.wait_for(vm, log, b'DESK-PASS', 90)
                raw = log.read_bytes()
                build.check(all(b'DESK-'+name in raw for name in
                            [b'VENDOR',b'XTERM',b'NOTES',b'WIFI',b'CLOSED',b'FAIL-CLOSED']) and
                            raw.count(b'PANEL-LAB TTY1') == 2, 'incomplete desktop proof')
            finally:
                if vm.poll() is None:
                    vm.kill()
                    vm.wait()
                print(log.read_bytes()[-2300:].decode(errors='replace'))
                screen = folder/'screen.raw'
                if screen.is_file() and screen.stat().st_size == 12441600:
                    (desk.stage.CACHE/'screen.raw').write_bytes(screen.read_bytes())
    result = report(bases, addon)
    desk.PROOF.write_text(json.dumps(result, indent=2)+'\n')
    print(result)


if __name__ == '__main__':
    main()
