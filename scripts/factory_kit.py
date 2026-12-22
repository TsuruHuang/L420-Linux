"""Compose the offline installer from pinned input bytes. Never accept a disk argument."""
import json
from scripts import kirin_packages as pkg
from scripts.partition_plan import B, plan
from probes.factory_readiness import reference, compatible

SIZE=510740398080
MEDIA=(1375035392,'2d01d53f1bbdab392e58fd3874a35029b728898e4f6722485785eded7d726621')
SHARING = {
    'usr/local/lib/kirin/share_control.py': (0o755, 'share_control.py'),
    'usr/local/lib/kirin/shared.py': (0o644, 'shared.py'),
    'usr/local/lib/kirin/uos_home.py': (0o644, 'uos_home.py'),
    'etc/systemd/system/kirin-shared.service': (0o644, 'storage/kirin-shared.service'),
    'etc/systemd/system/kirin-uos-home.service': (0o644, 'storage/kirin-uos-home.service'),
}


def section(raw, start, end):
    return raw[raw.index(start):raw.index(end,raw.index(start))]


def worker():
    parser=(pkg.ROOT/'scripts/partition_plan.py').read_bytes().replace(b'\r\n',b'\n')
    apply=pkg.read('split_apply.py')
    storage=pkg.read('factory_storage.py')
    # Test22 still uses the earlier boot-time chroot. The live desktop cannot
    # execute programs from secondary mounts on the factory kernel.
    health=pkg.read('factory_health.py')
    compile(health,'kcheck','exec')
    sharing={path:(mode,pkg.read('independent/'+name)) for path,(mode,name) in SHARING.items()}
    for path,(_,content) in sharing.items():
        if path.endswith('.py'):
            compile(content,path,'exec')
    storage=storage.replace(section(storage,b'def configure(',b'def populate('),
                            b'HEALTH='+repr(health).encode()+b'\nSHARING='+repr(sharing).encode()+
                            b'\n'+pkg.read('factory_offline.py')+b'\n\n')
    storage=storage.replace(b"call('chroot',str(target),'dash','-n','/usr/local/bin/kssh')",
                            b"call('dash','-n',str(dest))")
    pkg.require(b'chroot' not in storage,'offline worker must use RAM tools only')
    code=b'\n'.join([parser.split(b'def archived(')[0],pkg.read('split_table.py'),
                    section(pkg.read('split_check.py'),b'def call(',b'def protect('),
                    section(apply,b'def table(',b'def nodes('),
                    section(apply,b'def filesystem(',b'def clone_root('),
                    storage])
    compile(code,'factory-storage','exec')
    return code


def payload(files, release, table, data_id, volume, guid, *, size=SIZE, parts=None, internet=True):
    pkg.require(set(files)=={name+'.deb' for name in pkg.VERSIONS} and
                release['versions']==pkg.VERSIONS and
                {n:pkg.digest(files[n+'.deb'][1]) for n in pkg.VERSIONS}==release['packages'],
                'incomplete hardware set')
    pkg.require(type(internet) is bool, 'network choice')
    release = dict(release, internet=internet)
    files=dict(files)
    files['kssh']=0o600,pkg.read('partition_ssh.sh')
    files['profile.py']=0o600,pkg.read('independent/factory_profile.py')
    files['plan.json']=0o600,json.dumps(release,sort_keys=True).encode()
    old=reference() if parts is None else parts
    pkg.require(compatible(old,size),'unsupported seven-partition layout')
    info=dict(size=size,internet=internet,old=old,new=plan(table,size//B,old,48<<30),data_id=data_id,volume=volume,
              guid=guid,table=pkg.digest(table),manifest=pkg.digest(files['plan.json'][1]),
              profile=pkg.digest(files['profile.py'][1]),kssh=pkg.digest(files['kssh'][1]))
    return files,info
