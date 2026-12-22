"""No-network System boot, recovery and rejection tests. Disposable GPT only."""
import json
from pathlib import Path
import re
import tempfile
import uuid
from lab import home_check as lab,vm,build
from lab.build import check
from trial import system_build as system
from scripts.collect import digest


def spec():
    parts=[[a,b] for a,b in lab.SPEC['parts']]
    parts[4][1]+=1024*2048
    for row in parts[5:]:
        row[0]+=1024*2048
    return dict(lab.SPEC,parts=parts,system_size=1024*vm.MIB,
                system='44444444-2222-4333-8444-555555555555')


def main(managed=False,warm=False,linked=False):
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='system-lab-') as td:
        folder=Path(td)
        disk=folder/'home.raw'
        parts=vm.create_disk(disk,extra_data_mib=1024)
        cfg=spec()
        check(cfg['parts']==[[s*2048,n*2048] for _,s,n in parts],'layout')
        (folder/'seed.cpio').write_bytes(lab.seed(1024,system=True))
        lab.trial(folder,'seed',extra_data_mib=1024)
        vm.fixture(disk,folder,extra_data_mib=1024)
        swap=parts[6][1]*vm.MIB
        with disk.open('r+b') as f:
            f.seek(swap+1036)
            f.write(uuid.UUID(cfg['swap']).bytes)
            f.seek(swap+4096-10)
            f.write(b'SWAPSPACE2')
        def outside():
            with disk.open('rb') as f:
                head=f.read(vm.DATA_START)
                f.seek(parts[5][1]*vm.MIB)
                return digest(head+f.read())
        before=outside()
        base=system.home.base()
        addon=system.addon(cfg,base,managed=managed,warm=warm,linked=linked)
        image=folder/'trial.gz'
        image.write_bytes(base+addon)
        keys=[]
        for case,kind in [('system-write','aws'),('system-read','generic')]:
            lab.trial(folder,case,kind,extra_data_mib=1024,linked=linked)
            check(outside()==before,'changed outside Data')
            raw=(folder/(case+'.log')).read_bytes()
            check(b'less 590' in raw and b'Shutdown paused' not in raw,'tool or shutdown')
            keys.append(re.search(rb'256 SHA256:([a-zA-Z0-9+/]{43}) ',raw)[1])
        check(keys[0]==keys[1],'server identity changed')
        for case,offset,replacement in [('suspend',swap+4096-10,b'S1SUSPEND\0'),
                                        ('dirty',vm.DATA_START+1082,b'\0\0'),('wrong',0,b'')]:
            if case=='wrong':
                image.write_bytes(base+system.addon(dict(cfg,system=str(uuid.uuid4())),base,managed=managed,warm=warm,linked=linked))
            with disk.open('r+b') as f:
                f.seek(offset)
                original=f.read(len(replacement))
                f.seek(offset)
                f.write(replacement)
            fingerprint=vm.disk_hash(disk)
            lab.trial(folder,'system-'+case,extra_data_mib=1024)
            check(vm.disk_hash(disk)==fingerprint,'changed during refusal')
            with disk.open('r+b') as f:
                f.seek(offset)
                f.write(original)
        report=dict(base=digest(base),addon=digest(addon),install='aws',recover='generic',
                    native_ext4=True,home=True,stable_key=True,less=True,closed=True,
                    refused=['suspend','dirty','wrong'],outside_data_unchanged=True)
        name='candidate-tested.json' if (system.CACHE/'device.json').exists() else 'tested.json'
        if managed:
            name='linked-tested.json' if linked else ('warm-tested.json' if warm else 'managed-tested.json')
        (system.CACHE/name).write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    main()
