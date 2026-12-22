"""Assemble the dedicated boot entry and its fallbacks on the pinned Windows controller."""
import base64
import json
import re
import uuid

from lab.build import check
from scripts import partition_backup as backup, partition_plan, partition_ram as maint, partition_stage as stage
from scripts.collect import digest
from trial import split_build as boot
from trial.home_build import PARTS


def prepare(folder):
    check(folder.parent == backup.ROOT and folder.resolve()==folder and
          re.fullmatch(r'offline-[a-z0-9_]+',folder.name), 'private backup folder')
    target=json.loads(backup.unseal(folder/'target.dpapi'))
    for name in ('volume','guid','ram'):
        check(str(uuid.UUID(target[name]))==target[name], 'private identity')
    old, = [p.parent for p in maint.host.LOGS.glob('*-stock/boot.dpapi')]
    meta, layer, menu=maint.prepare(old)
    spec=json.loads(maint.system_host.MANIFEST.read_text())['device']
    check(spec['parts']==PARTS and spec['disk']=='sdd','previous layout')
    base=boot.daily.old.ram.native.system.home.base()
    new=partition_plan.original()
    station=dict(spec,parts=new)
    cfg=dict(station,bytes=maint.jammy_shape.PIN[0],sha256=maint.jammy_shape.PIN[1],volume=target['volume'])
    reserve=maint.backup.unseal('kirin-reserve.gz',meta['keep']['kirin-reserve.gz'])
    addons={'kirin-partition.gz':boot.maintenance.pack(*boot.root_parts(cfg,base)),
            'kirin-check8.gz':boot.fallback(cfg,base,True),
            'kirin-daily8.gz':boot.fallback(cfg,base,False),
            'kirin-station8.gz':boot.station(station,reserve),
            'kirin-recovery.gz':boot.rescue(base)}
    interim,final=boot.menus(menu)
    assets=dict(addons,interim=interim,final=final)
    for name,raw in assets.items():
        check(len(raw)<128000 and b'BEGIN OPENSSH PRIVATE KEY' not in raw,'unsafe boot asset')
        path=folder/('final-v2.dpapi' if name=='final' else name+'.dpapi')
        if not path.exists():
            backup.seal(path,raw)
        check(backup.unseal(path)==raw,'boot plan changed')
    return dict(target,old=PARTS,new=new,before=digest(menu),data_id=spec['data'],swap_id=spec['swap'],
                anchor=spec['anchor'],stock=meta['stock'],keep=dict(meta['keep'],**{'kirin-data-check.gz':digest(layer)}),
                assets={k:base64.b64encode(v).decode() for k,v in assets.items()})


def assemble(folder, apply=False):
    info=prepare(folder)
    if apply:
        verified=backup.unseal(folder/'verified.dpapi')
        check(verified==backup.unseal(folder/'volumes.dpapi'), 'unverified backup')
        manifest=json.loads(verified)
        check(manifest['table']==digest(partition_plan.archived()) and
              [s['number'] for s in manifest['volumes']]==list(backup.ORDER),'backup binding')
        for spec in manifest['volumes']:
            check(spec['size']==PARTS[spec['number']-1][1]*512, 'archive capacity')
            stream=backup.Parts(folder,spec)
            while stream.read(backup.CHUNK):
                pass
    probe = (stage.HERE/'probes/partition-offline.py').read_bytes().split(b'if __name__')[0]
    code = probe + b'\ninfo='+repr(info).encode()+b'\n'
    for file in ('split_table.py','split_check.py'):
        code += b'\n'+(stage.ROOT/file).read_bytes()+b'\n'
    if apply:
        from inspect import getsource
        parser = getsource(partition_plan).split('def archived(')[0]
        code += b'\n'+parser.encode()+b'\n'
        code += (stage.ROOT/'split_apply.py').read_bytes()
    else:
        code += b'\naudit_only()\n'
    return code.replace(b'\r\n',b'\n')


def control(ssh,cwd,name,apply):
    check(name and re.fullmatch(r'offline-[a-z0-9_]+',name), 'specify private archive name')
    stage.send(ssh,cwd,assemble(backup.ROOT/name,apply), 'Installation' if apply else 'Plan')
