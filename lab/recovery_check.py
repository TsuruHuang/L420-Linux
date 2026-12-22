"""Cut a disposable VM's power after sync and verify the image-copy recovery code."""
from pathlib import Path
import json
import tempfile
import subprocess as sp
from lab import build, home_check, vm
from lab.remote import wait_for
from scripts import system_host as host
from trial import system_build as system


def exercise(jammy=False):
    cfg=dict(home_check.SPEC)
    probe=host.program().split("def inspect(")[0]
    code=(system.HERE/'recover_copy.py').read_text()
    if jammy:
        from scripts import jammy_disk_copy
        code=jammy_disk_copy.body()
        cfg.update(system=cfg.pop('home'),system_size=cfg['size'])
    code=system.replace(code.encode(),b"size+32*1024**3",b"size+32*1024**2").decode()
    code=code.replace("require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'ac')",
                      "require(cfg['disk']=='vda','fixture')")
    test=(probe+'''
cfg='''+repr(cfg)+'''
require(os.getpid()==1 and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'lab')
require(open('/dev/vda','rb').read(32784)[-16:]==b'KIRIN-LAB-GPT-01','fixture')
DATA=Path('/data')
DATA.mkdir(exist_ok=True)
FOLDER=DATA/'root/.kirin-ubuntu-v1'
def inspect():
    return {k:v for k,v in cfg.items() if k!='home'}
'''+code.split("if __name__")[0]+'''
tool('mount','/dev/vda5','/data')
try:
    src=FOLDER/'home.img'
    if 'cut_test' in Path('/proc/cmdline').read_text().split():
        dev=tool('losetup','--show','--find',str(src))
        tool('mount',dev,'/mnt')
        Path('/mnt/marker').write_text('check')
        os.sync()
        print('LAB-CUT',flush=True)
        import time
        time.sleep(90)
    else:
        require(journal(src),'dirty')
        recover(cfg,'home','clone')
        recover(cfg,'home','activate')
        require(journal(FOLDER/'home.before-recovery-04') and not journal(src),'journal')
        dev=tool('losetup','--read-only','--show','--find',str(src))
        tool('mount','-o','ro,noload',dev,'/mnt')
        require(Path('/mnt/marker').read_text()=='check','marker')
        tool('umount','/mnt')
        tool('losetup','-d',dev)
        tool('umount','/data')
        print('LAB-RECOVERED',flush=True)
except Exception as e:
    import traceback
    traceback.print_exc()
    print(getattr(e,'stderr',b'')[-500:],flush=True)
    print('LAB-FAILED',flush=True)
import time
time.sleep(10)
''').encode()
    if jammy:
        test=system.replace(test,b"if k!='home'",b"if k not in ('system','system_size')")
        test=system.replace(test,b"tool('mount','/dev/vda5','/data')",b"""def check_desktop(p,identity):
    require(p.name=='desktop.recovered-01' and fsid(p)==identity,'copy')
tool('mount','/dev/vda5','/data')
dest=DATA/'root/.kirin-jammy-v1'
if 'cut_test' in Path('/proc/cmdline').read_text().split():
    dest.mkdir(mode=0o700)
    (FOLDER/'home.img').rename(dest/'desktop.img')
FOLDER=dest""")
        test=system.replace(test,b"src=FOLDER/'home.img'",b"src=FOLDER/'desktop.img'")
        test=system.replace(test,b"recover(cfg,'home'",b"recover(cfg,'system'",2)
        test=system.replace(test,b'home.before-recovery-04',b'desktop.before-recovery-01')
    return test


def main(jammy=False):
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='recovery-') as td:
        folder=Path(td)
        disk=folder/'home.raw'
        vm.create_disk(disk)
        (folder/'seed.cpio').write_bytes(home_check.seed())
        home_check.trial(folder,'seed')
        base=system.home.base()
        early=(system.HERE/'early.sh').read_bytes().split(b'if [ "$terminal" = 1 ]')[0]
        c=build.Cpio()
        c.add('exercise',exercise(jammy))
        c.add('recover-test',early+b'cat /exercise >/newroot/check.py\ntrap - EXIT\nexec switch_root /newroot /usr/bin/python3 -I -u /check.py\n')
        c.add('TRAILER!!!',mode=0)
        (folder/'check.gz').write_bytes(base+bytes(-len(base)%4)+c.raw)
        for flag,marker in [('cut_test',b'LAB-CUT'),('check_copy',b'LAB-RECOVERED')]:
            vm.fixture(disk,folder)
            args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
                  '-m','3072','-no-user-config','-nodefaults','-nic','none','-monitor','none','-display','none',
                  '-no-reboot','-serial','stdio','-kernel',build.CACHE/'aws.kernel','-initrd','check.gz',
                  '-append','console=ttyAMA0 loglevel=4 root=/dev/ram0 noresume kirin_ram_trial rdinit=/recover-test '+flag,
                  '-drive','file=home.raw,if=none,format=raw,id=holder',
                  '-device','virtio-blk-device,drive=holder,discard=off,write-zeroes=off']
            log=folder/(flag+'.log')
            with log.open('wb') as f,sp.Popen(args,cwd=folder,stdout=f,stderr=sp.STDOUT,stdin=sp.DEVNULL) as q:
                try:
                    wait_for(q,log,marker,125)
                finally:
                    q.kill()
            print(flag,'passed',flush=True)


if __name__=='__main__':
    main()
