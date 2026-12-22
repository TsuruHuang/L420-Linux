"""Test the RAM panel with the generic ARM64 kernel. Lab overlay never enters the field addon."""
import gzip
import json
from pathlib import Path
import subprocess as sp
import tempfile

from lab import build, remote, panel_dtb
from scripts.collect import digest
from trial import panel_build as panel, panel_kms


def fixture(kms=False):
    c = build.Cpio()
    guest = (build.LAB/'panel_guest.py').read_bytes()
    if kms:
        # The console's fb0 is not the active DRM scanout. Read virtual screen RAM from QEMU.
        guest = (guest[:guest.index(b'    # Check the actual framebuffer')] +
                 b"    time.sleep(2)\n    print('KMS-SCANOUT')\n    time.sleep(2)\n" +
                 guest[guest.index(b'    for _ in range(2):'):])
        guest = guest.replace(b"            expected = ", b"""            assert 'modeset(0)' in ns['LOG'].read_text()
            expected = """)
    c.add('lab.py', guest)
    original = b'exec switch_root /newroot /usr/bin/python3 -ISBu /panel/panel.py'
    build.check(panel.entry().count(original) == 1, 'lab hook')
    c.add('panel-init', panel.entry().replace(original, b"""cat /lab.py > /newroot/lab.py
exec switch_root /newroot /usr/bin/python3 -ISBu /lab.py"""))
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, mtime=0)


def main(kms=False):
    records = panel.stage.stage()
    base, addon, overlay = panel.base(), panel.addon(records), fixture(kms)
    extra = panel_kms.addon() if kms else b''
    kernel = build.CACHE/'generic.kernel'
    build.check(digest(kernel.read_bytes()) == json.loads(
        (remote.ROOT/'evidence/phase2.json').read_text())['payloads'][kernel.name], 'kernel')
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='panel-') as d:
        folder = Path(d)
        (folder/'lab.gz').write_bytes(base+addon+extra+overlay)
        log = folder/'console'
        args = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
                '-smp', '2', '-m', '3072', '-display', 'none', '-no-user-config', '-nodefaults',
                '-monitor', 'none', '-serial', 'stdio', '-nic', 'none', '-no-reboot', '-kernel', kernel,
                '-initrd', 'lab.gz', '-append', 'console=ttyAMA0 loglevel=4 '+panel.FLAGS]
        dump = args.copy()
        dump[2] += ',dumpdtb=virt.dtb'
        sp.run(dump, cwd=folder, stdin=sp.DEVNULL, timeout=12, check=True)
        (folder/'panel.dtb').write_bytes(panel_dtb.framebuffer((folder/'virt.dtb').read_bytes()))
        args.extend(['-dtb', 'panel.dtb'])
        if kms:
            log.touch()
            args[args.index('-monitor')+1] = 'stdio'
            args[args.index('-serial')+1] = 'file:console'
        output = folder/'monitor' if kms else log
        with output.open('wb') as f, sp.Popen(args, cwd=folder, stdin=sp.PIPE if kms else sp.DEVNULL,
                                              stdout=f, stderr=sp.STDOUT) as vm:
            try:
                if kms:
                    remote.wait_for(vm, log, b'KMS-SCANOUT', 140)
                    for x, y in [(310, 230), (280, 211)]:
                        address = 0xfc000000+4*(y*2160+x)
                        vm.stdin.write(f'xp /1wx 0x{address:x}\n'.encode())
                    vm.stdin.flush()
                remote.wait_for(vm, log, b'PANEL-LAB PASS', 180)
                raw = log.read_bytes()
                if kms:
                    import re
                    colors = re.findall(rb': 0x..([a-f0-9]{6})\s', output.read_bytes().lower())
                    print('scanout pixels', colors)
                    build.check(colors == [b'53e1b6', b'101f35'], 'KMS scanout')
                build.check(raw.count(b'PANEL-LAB TTY1') == 3 and (kms or b'PANEL-LAB FRAMEBUFFER' in raw),
                            'missing panel or console proof')
                build.check(all(b'PANEL-LAB CLOSED '+m in raw for m in (b'ESC', b'TIMEOUT', b'FAIL')),
                            'incomplete panel trial')
            finally:
                if vm.poll() is None:
                    vm.kill()
                print(log.read_bytes()[:3800].decode(errors='replace'))
    report = dict(base=digest(base), addon=digest(addon), fixture=digest(overlay),
                  packages=len(records)-1, kernel='generic', driver='fbdev', disk=False, nic=False,
                  libinput=['space', 'move', 'click'], closed=['ESC', 'TIMEOUT', 'FAIL'],
                  framebuffer_pixels=True, tty1_uid=1000)
    if kms:
        report.update(driver='modesetting', kms=digest(extra))
    (panel_kms.PROOF if kms else panel.PROOF).write_text(json.dumps(report, indent=2)+'\n')
    print(report)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kms', action='store_true')
    main(parser.parse_args().kms)
