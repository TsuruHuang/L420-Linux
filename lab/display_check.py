"""Standalone ARM64 Xorg lab. No disks, network, host graphics or real boot files."""
from pathlib import Path
import json
import subprocess as sp
import tempfile

from lab import build, remote
from scripts import display_stage as stage
from scripts.collect import digest
from trial import build as trial


def main():
    records=stage.stage()
    image=(trial.CACHE/'wired/kirin-ubuntu-ram.gz').read_bytes()
    pinned=json.loads((remote.ROOT/'evidence/wired.json').read_text())
    build.check(digest(image)==pinned['image_sha256'],'base')
    kernel=build.CACHE/'generic.kernel'
    build.check(digest(kernel.read_bytes())==json.loads(
        (remote.ROOT/'evidence/phase2.json').read_text())['payloads'][kernel.name],'kernel')
    c=build.Cpio()
    for name,rec in sorted(records.items()):
        raw=(stage.CACHE/Path(rec['Filename']).name).read_bytes()
        build.check(digest(raw)==rec['SHA256'],'package changed')
        c.add(name+'.deb',raw)
    for name in ['display_check.sh','x11_probe.py']:
        c.add(name,(build.LAB/name).read_text(encoding='utf8').encode())
    early=(trial.HERE/'early.sh').read_text().split('if [ "$terminal" = 1 ]; then')[0]
    c.add('display-init',(early+"""
mkdir /newroot/display-lab
for file in /*.deb /display_check.sh /x11_probe.py; do cat "$file" > "/newroot/display-lab$file"; done
trap - EXIT
exec switch_root /newroot /bin/bash /display-lab/display_check.sh
""").encode())
    c.add('TRAILER!!!',mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='display-') as d:
        folder=Path(d)
        (folder/'probe.gz').write_bytes(image+bytes(-len(image)%4)+c.raw)
        log=folder/'console'
        args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
              '-m','3072','-display','none','-no-user-config','-nodefaults','-monitor','none',
              '-serial','stdio','-nic','none','-no-reboot','-kernel',kernel,'-initrd','probe.gz',
              '-append','console=ttyAMA0 loglevel=4 '+trial.TERMINAL_FLAGS+' rdinit=/display-init kirin_display_lab']
        with log.open('wb') as f,sp.Popen(args,cwd=folder,stdin=sp.DEVNULL,stdout=f,stderr=sp.STDOUT) as vm:
            try:
                remote.wait_for(vm,log,b'LAB-X11-CLOSED',165)
                build.check(all(row in log.read_bytes() for row in
                                (b'LAB-X11-LIBRARIES',b'virtual screen 2160 1440',b'LAB-X11-PIXELS')),
                            'missing readback')
            except RuntimeError:
                print(log.read_bytes()[:2100].decode(errors='replace'))
                raise
            finally:
                if vm.poll() is None:
                    vm.kill()
        print('X11 window pixel readback and server exit passed')
        report=dict(base=digest(image),test_layer=digest(c.raw),packages=len(records),
                    kernel='generic',nic=False,disk=False,driver='dummy',client_uid=1000,window_pixels=True,
                    screen=[2160,1440],checked_shared_libraries=['fbdev','libinput'],server_closed=True)
        (stage.CACHE/'tested.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    main()
