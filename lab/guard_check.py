"""Prove that the complete simulated disk stays byte-identical across the rehearsal."""
import json
from pathlib import Path
import tempfile
import uuid
from lab import build,home_check as lab,vm,system_check
from scripts.collect import digest
from trial import system_build as system


def main(compare=False,link=False):
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='guard-') as td:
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
        image=folder/'trial.gz'
        image.write_bytes(base+system.addon(cfg,base))
        lab.trial(folder,'system-write',extra_data_mib=1024)
        addon=system.addon(cfg,base,rehearsal=not compare,compare=compare,link=link)
        image.write_bytes(base+addon)
        fingerprint=vm.disk_hash(disk)
        for kind in ('aws','generic'):
            case='system-link' if link else ('system-compare' if compare else 'system-rehearsal')
            lab.trial(folder,case,kind,extra_data_mib=1024)
            build.check(vm.disk_hash(disk)==fingerprint,'rehearsal modified disk')
        report=dict(base=digest(base),addon=digest(addon),kernels=['aws','generic'],
                    unchanged=True,loaded_package=True,closed=True)
        name='link-tested.json' if link else ('compare-tested.json' if compare else 'guard-tested.json')
        (system.CACHE/name).write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    main()
