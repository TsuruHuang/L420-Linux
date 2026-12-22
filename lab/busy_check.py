"""Reproduce shutdown with an isolated helper left in a private root. QEMU only."""
import gzip
import io
import tarfile
import tempfile
import uuid
from pathlib import Path
from lab import build,home_check as lab,vm,system_check
from trial import system_build as system
from scripts import boot_archive


def fixture(addon):
    _,files=boot_archive.members(addon)
    raw=files['system.tar'][1]
    buf=io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(raw)) as src,tarfile.open(fileobj=buf,mode='w') as out:
        for info in src:
            body=src.extractfile(info).read()
            if info.name=='usr/local/sbin/kirin-system':
                anchor=b"    T['interactive'](tty)"
                body=system.replace(body,anchor,b"""    require(spec['disk']=='vda' and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'lab only')
    if os.fork()==0:
        os.chdir('/var')
        os.chroot('.')
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        print('LAB-PRIVATE-ROOT',flush=True)
        time.sleep(20)
        os._exit(0)
"""+anchor)
                info.size=len(body)
            out.addfile(info,io.BytesIO(body))
    c=build.Cpio()
    c.add('system.tar',buf.getvalue())
    c.add('system-init',files['system-init'][1])
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(c.raw,mtime=0)


def main(managed=False,warm=False,linked=False):
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='busy-lab-') as td:
        folder=Path(td)
        disk=folder/'home.raw'
        parts=vm.create_disk(disk,extra_data_mib=1024)
        cfg=system_check.spec()
        (folder/'seed.cpio').write_bytes(lab.seed(1024,system=True))
        lab.trial(folder,'seed',extra_data_mib=1024)
        vm.fixture(disk,folder,extra_data_mib=1024)
        with disk.open('r+b') as f:
            f.seek(parts[6][1]*vm.MIB+1036)
            f.write(uuid.UUID(cfg['swap']).bytes)
            f.seek(parts[6][1]*vm.MIB+4096-10)
            f.write(b'SWAPSPACE2')
        base=system.home.base()
        (folder/'trial.gz').write_bytes(base+fixture(system.addon(cfg,base,managed=managed,warm=warm,linked=linked)))
        lab.trial(folder,'system-write',extra_data_mib=1024,linked=linked)
        log=(folder/'system-write.log').read_bytes()
        build.check(b'LAB-PRIVATE-ROOT' in log,'helper did not start')
        if managed:
            build.check(b'Shutdown paused' not in log and b'Supervisor in RAM' in log,'supervised exit')
            import json
            from scripts.collect import digest
            record={'addon':digest(system.addon(cfg,base,managed=True,warm=warm,linked=linked)),'private_root_closed':True}
            (system.CACHE/('linked-busy.json' if linked else ('warm-busy.json' if warm else 'managed-busy.json'))).write_text(json.dumps(record))
        print('shutdown paused:',log.count(b'Shutdown paused'))
        for line in log.splitlines():
            if b'umount:' in line:
                print(line[:150])


if __name__=='__main__':
    main()
