"""QEMU ARM64 local console only. No storage, host directory, guest network or SSH."""
import gzip
import json
from pathlib import Path
import subprocess as sp
import tempfile
from lab import build, panel_dtb, remote
from scripts.collect import digest
from trial import gnome_build as desk


def fixture(tools=False, debug=False):
    support = (build.LAB/'panel_guest.py').read_bytes()
    support = support[:support.index(b'def inject(')] + support[support.index(b'def test_console('):support.index(b'def main():')]
    c = build.Cpio()
    guest = (build.LAB/'gnome_guest.py').read_bytes()
    entry = desk.entry()
    if tools:
        from trial import gnome_tools
        entry = gnome_tools.entry()
        support = support.replace(b'range(1, 84)', b'range(1, 112)')
        guest = guest.replace(b'    keyboard, pad =', b'    mouse = mouse_device()\n    keyboard, pad =')
        guest = guest.replace(b'drive(dev, pad)', b'drive(dev, pad, mouse)').replace(
            b'drive(keyboard, pad)', b'drive(keyboard, pad, mouse)')
        guest = guest.replace(b"    print('DESK-XTERM')", b"    print('DESK-XTERM')\n    check_inputs(dev, mouse)")
        anchor = b"    print('DESK-WIFI')\n"
        build.check(guest.count(anchor) == 1, 'radio test')
        guest = (build.LAB/'gnome_tools_guest.py').read_bytes()+b'\n'+guest.replace(
            anchor, anchor+b'    check_reopen(dev, shell)\n')
    if debug:
        from trial import gnome_debug
        entry = gnome_debug.entry()
        guest = (build.LAB/'gnome_debug_guest.py').read_bytes()+b'\n'+guest
        guest = guest.replace(b"    D['configure_gnome']()", b"""    D['configure_gnome']()
    Path('/run/sshd').mkdir(mode=0o755, exist_ok=True)
    setup_debug()""")
        guest = guest.replace(b'    check_inputs(dev, mouse)\n', b'    check_inputs(dev, mouse)\n    check_debug(dev)\n')
        guest = guest.replace(b"    print('DESK-CLOSED')", b"    print('DESK-CLOSED')\n    check_gui(keyboard)")
    c.add('gnome-lab.py', support+guest)
    hook = b'exec switch_root /newroot /usr/bin/python3 -ISBu /panel/gnome.py'
    build.check(entry.count(hook) == 1, 'desktop lab hook')
    c.add('gnome-init', entry.replace(hook, b"""cat /gnome-lab.py > /newroot/lab.py
exec switch_root /newroot /usr/bin/python3 -ISBu /lab.py"""))
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, mtime=0)


def report(bases, addon):
    return dict(layers=list(map(digest, bases)), gnome=digest(addon), fixture=digest(fixture()),
                packages=len(desk.stage.PACKAGES), disk=False, nic=False, screen=[2160,1440],
                xterm_uid=1000, shell=True, software_mesa=True, alt_tab=True,
                vendor_version='2.9', synthetic_wifi_request=True,
                tty1_after=['logout','missing_manager'])


def tools_report(bases, addon, patch):
    return dict(report(bases, addon), tools=digest(patch), tools_fixture=digest(fixture(True)),
                radio_close_and_reopen=True, current_mode=True, mouse_motion=True, arrow_keys=4)


def debug_report(bases, addon, patch, debug):
    return dict(tools_report(bases,addon,patch), debug=digest(debug), debug_fixture=digest(fixture(True,True)),
                ssh_loopback_only=True, closed_before_and_after=True, ssh_uid=1000, sftp=True,
                unpaired_denied=True, gui_request=True, glx='llvmpipe')


def main(tools=False, debug=False):
    bases = desk.bases()
    addon = desk.addon(desk.stage.stage())
    patch = b''
    layer = b''
    proof = desk.PROOF
    if tools:
        from trial import gnome_tools
        build.check(json.loads(proof.read_text()) == report(bases, addon), 'base proof')
        patch = gnome_tools.addon()
        proof = gnome_tools.PROOF
    if debug:
        from trial import gnome_debug
        build.check(json.loads(proof.read_text()) == tools_report(bases,addon,patch), 'input proof')
        layer = gnome_debug.addon()
        proof = gnome_debug.PROOF
    print('GNOME extension bytes', len(addon), flush=True)
    kernel = build.CACHE/'generic.kernel'
    build.check(digest(kernel.read_bytes()) == json.loads(
        (remote.ROOT/'evidence/phase2.json').read_text())['payloads'][kernel.name], 'kernel')
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='gnome-') as d:
        folder = Path(d)
        (folder/'lab.gz').write_bytes(b''.join(bases)+addon+patch+layer+fixture(tools, debug))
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
                print('QEMU',folder.name,flush=True)
                remote.wait_for(vm, log, b'DESK-SCREEN', 380)
                vm.stdin.write(b'pmemsave 0xfc000000 12441600 screen.raw\n')
                vm.stdin.flush()
                try:
                    remote.wait_for(vm, log, b'DESK-PASS', 210)
                except RuntimeError:
                    if vm.poll() is None:
                        import time
                        vm.stdin.write(b'pmemsave 0xfc000000 12441600 failure.raw\n')
                        vm.stdin.flush()
                        time.sleep(1)
                        if (folder/'failure.raw').exists():
                            (desk.stage.CACHE/'failure.raw').write_bytes((folder/'failure.raw').read_bytes())
                    raise
                raw = log.read_bytes()
                if debug:
                    build.check(all(t in raw for t in (b'GUI-REQUEST',b'SSH-OFF',b'UNPAIRED-DENIED',b'SSH-USER',
                                b'SSH-FILES',b'SSH-SAMPLE',b'SSH-CLOSED')), 'debug')
                if tools:
                    build.check(all(tag in raw for tag in (b'WINDOW-REOPENED', b'ACTIVE-MODE', b'MOUSE-MOVE',
                                    b'ARROWS-OK', b'Detected mouse: 1')), 'controls')
                build.check(b'GNOME-MESA' in raw and b'GNOME Shell started' in raw and
                            b'Failed to load background' not in raw and all(b'DESK-'+name in raw for name in
                            [b'VENDOR',b'XTERM',b'WIFI',b'CLOSED',b'FAIL-CLOSED']) and
                            raw.count(b'PANEL-LAB TTY1') == 2, 'incomplete desktop proof')
            finally:
                if vm.poll() is None:
                    vm.kill()
                    vm.wait()
                print(log.read_bytes()[-4800:].decode(errors='replace'))
                screen = folder/'screen.raw'
                if screen.is_file() and screen.stat().st_size == 12441600:
                    (desk.stage.CACHE/'screen.raw').write_bytes(screen.read_bytes())
            pixels = screen.read_bytes()
            build.check(len(pixels) == 12441600 and pixels.count(bytes.fromhex('31210e')) > 200000
                        and pixels.count(bytes.fromhex('432d10')) > 30000, 'terminal / radio pixels')
    result = tools_report(bases, addon, patch) if tools else report(bases, addon)
    if debug:
        result = debug_report(bases, addon, patch, layer)
    proof.write_text(json.dumps(result, indent=2)+'\n')
    print(result)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--tools', action='store_true')
    parser.add_argument('--debug', action='store_true')
    args = parser.parse_args()
    main(args.tools or args.debug, args.debug)
