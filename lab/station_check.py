"""Two offline GNOME boots using a private synthetic GPT and the real linked state machine."""
from pathlib import Path
import json
import subprocess as sp
import tempfile
import uuid
import time

from lab import system_check as system, vm, build, remote
from scripts.collect import digest
from scripts.boot_archive import members
from trial import workstation_build as w

SIZE=3072
CACHE=w.stage.CACHE
MIB=vm.MIB


def spec():
    data=system.spec()
    data['system_size']=SIZE*MIB
    data['parts'][4][1]+=(SIZE-1024)*2048
    for row in data['parts'][5:]:
        row[0]+=(SIZE-1024)*2048
    return data


def seed(folder):
    disk=folder/'home.raw'
    parts=vm.create_disk(disk,extra_data_mib=SIZE)
    build.check(spec()['parts']==[[s*2048,n*2048] for _,s,n in parts],'layout')
    raw=system.lab.seed(1024,system=True)
    name=b'home-lab-only'
    pos=raw.rindex(name)
    tail=raw[pos:].replace(b'1024M',b'3072M').replace(b'1476395008',b'3623878656')
    build.check(len(tail)==len(raw)-pos and tail.count(b'3072M')==2 and
                b'3623878656' in tail,'seed hook')
    (folder/'seed.cpio').write_bytes(raw[:pos]+tail)
    system.lab.trial(folder,'seed',extra_data_mib=SIZE)
    vm.fixture(disk,folder,extra_data_mib=SIZE)
    with disk.open('r+b') as f:
        f.seek(parts[6][1]*MIB+1036)
        f.write(uuid.UUID(spec()['swap']).bytes)
        f.seek(parts[6][1]*MIB+4096-10)
        f.write(b'SWAPSPACE2')


def protected(folder):
    with (folder/'home.raw').open('rb') as disk:
        head=disk.read(vm.DATA_START)
        disk.seek((393+SIZE)*MIB)
        return digest(head+disk.read())


INSTALL = b"""from pathlib import Path
import os,runpy
assert os.getuid()==0 and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
assert {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'}
try:
    runpy.run_path('/panel/install.py')['provision']()
except Exception:
    log=Path('/run/apt-station.log')
    if log.exists():
        print(log.read_text(errors='replace')[-2000:])
    raise
print('STATION-INSTALLED')
"""


def boot(folder, case, support, *, overlay=None):
    vm.fixture(folder/'home.raw',folder,extra_data_mib=SIZE)
    base=w.system.home.base()
    extra=w.addon(spec(),base,support)
    image=folder/'station.gz'
    with image.open('wb') as f:
        f.write(base)
        f.write((folder/'packages.gz').read_bytes())
        f.write(extra)
        if overlay:
            f.write(overlay(extra))
    kernel=build.CACHE/'generic.kernel'
    build.check(digest(kernel.read_bytes())==w.system.home.net.records('phase2.json')['payloads'][kernel.name],
                'simulation kernel')
    cmd=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','4',
         '-m','4096','-no-user-config','-nodefaults','-nic','none','-monitor','none','-display','none',
         '-no-reboot','-serial','stdio','-kernel',kernel,'-initrd',image.name,
         '-append','console=ttyAMA0 panic=1 loglevel=4 '+(w.FLAGS.replace('/station-init','/reserve-init') if overlay else w.FLAGS),
         '-drive','file=home.raw,if=none,format=raw,id=holder',
         '-device','virtio-blk-device,drive=holder,discard=off,write-zeroes=off']
    log=folder/(case+'.log')
    before=protected(folder)
    print('VM',folder.name,case,flush=True)
    with log.open('wb') as out, sp.Popen(cmd,cwd=folder,stdin=sp.PIPE,stdout=out,stderr=sp.STDOUT) as proc:
        try:
            remote.wait_for(proc,log,b'KIRIN INPUT',130)
            proc.stdin.write(b'\n')
            proc.stdin.flush()
            remote.wait_for(proc,log,b'KIRIN HOME - Storage safely closed',2050)
            build.check(proc.wait(timeout=35)==0,'simulation exit')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    raw=log.read_bytes()
    build.check(before==protected(folder),'protected layout')
    if b'STATION-'+case.upper().encode() not in raw or any(x in raw for x in
            (b'Kernel panic',b'Shutdown paused',b'KIRIN STOP',b'SESSION STOP')):
        print(raw[-2300:].decode(errors='replace'))
        raise RuntimeError('station test failed')
    print('PASS',case,flush=True)
    return digest(extra)


def create():
    folder=Path(tempfile.mkdtemp(dir=build.CACHE,prefix='station-'))
    print('Workspace',folder.name,flush=True)
    seed(folder)
    (folder/'packages.gz').write_bytes(w.package_layer())
    return folder


def desktop(case):
    from trial import station_desktop
    support=station_desktop.support()
    support['runtime.py']=support.pop('start.py')
    support['start.py']=(build.LAB/'station_guest.py').read_bytes()
    support['case']=case.encode()
    support['panel.conf']=b"""Section "Device"
    Identifier "internal"
    Driver "dummy"
    VideoRam 128000
EndSection
Section "Monitor"
    Identifier "display"
    HorizSync 10-200
    VertRefresh 20-100
    Modeline "2160x1440" 214.0 2160 2208 2240 2400 1440 1443 1448 1486
EndSection
Section "Screen"
    Identifier "screen"
    Device "internal"
    Monitor "display"
    DefaultDepth 24
    SubSection "Display"
        Depth 24
        Modes "2160x1440"
    EndSubSection
EndSection
"""
    return support


def verify(folder):
    from trial import station_desktop
    package=(folder/'packages.gz').read_bytes()
    proof=dict(packages=digest(package),disk='synthetic',network=False)
    for case in ('write','read'):
        proof[case]=boot(folder,case,desktop(case))
    proof['field_template']=digest(w.addon(spec(),w.system.home.base(),station_desktop.support()))
    (CACHE/'proof.json').write_text(json.dumps(proof,indent=2))


if __name__=='__main__':
    folder=create()
    verify(folder)
