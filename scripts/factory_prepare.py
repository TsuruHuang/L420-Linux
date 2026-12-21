"""Build an enrolled pair of boot archives from one stock UOS machine."""
import base64
import io
import json
import os
from pathlib import Path
import tempfile
import uuid
import zipfile
from scripts import factory_kit as kit, kirin_packages as pkg, trial_host as host
from trial import factory_boot as boot
from scripts import vendor_radio

check=pkg.require
PACK_NAME='kirin-l420d-uos1050-v1.zip'
PACK_SHA='3a13fa9b7d13cf9191cc6770fdfd30a66b0e8252e66c2a0d1e659db4a9527447'

# Stock bytes include a final LF absent from four configs on the validated desktop.
STOCK_AUDIO={
    pkg.SOUND+'analog-input-internal-mic-huawei.conf':'8a16fe64c0db9c8155c65f4d52d6b6c4f8cd9527ff3e3b24396fd0aebc57e6c4',
    pkg.SOUND+'analog-output-speaker-huawei.conf':'4949c8ab0d112ad75b99e42f1e453a9199b426759180a37d6e30c1ec224dd829',
    pkg.SOUND+'config.xml':'92126688aef7be7d693e1d6d99915a17034755c645bb634ceecd0a86f21ccdc4',
    pkg.SOUND+'pulse-huawei-6-channels.conf':'bf172fceed2152455b56b53505e2b204ee0f2afca4cb2da750ddd18c2bf00e68',
}


def requests():
    result={}
    for dest,sha in pkg.pins().items():
        name=dest.split('/')[-1]
        mixer='usr/share/pulseaudio/alsa-mixer/'
        if dest==pkg.LIB+'busybox':
            continue
        if dest.startswith('vendor/'):
            paths=[dest]
        elif dest.startswith('usr/lib/firmware/'):
            paths=[dest[4:],dest]
        elif name=='hciattach-hisi':
            paths=['usr/bin/hciattach']
        elif name=='hwaudioservice-alt':
            paths=['usr/share/hw-audio/hwaudioservice']
        elif name.startswith('lib'):
            paths=[d+name for d in ('usr/lib/aarch64-linux-gnu/','usr/lib/','lib/aarch64-linux-gnu/',
                                   'usr/share/hw-audio/','usr/local/lib/','vendor/lib64/')]
        elif name.startswith('analog-'):
            paths=[mixer+'paths/'+name]
        elif name.startswith('pulse-'):
            paths=[mixer+'profile-sets/'+name]
        elif '/nxp/' in dest:
            paths=['odm/etc/audio/nxp/'+name]
        else:
            paths=[d+name for d in ('usr/share/hw-audio/','odm/etc/audio/','vendor/etc/audio/','etc/hw-audio/')]
        result[dest]=(STOCK_AUDIO.get(dest,sha),paths)
    for path,sha in vendor_radio.HISI.items():
        result[path]=(sha,[path])
    return result


def driver_bytes(raw):
    check({k:pkg.digest(v) for k,v in raw.items()}=={k:v[0] for k,v in requests().items()},
          'unexpected UOS driver inventory or version')
    assets=raw.copy()
    pins=pkg.pins()
    for name in STOCK_AUDIO:
        data=assets[name]
        check(data.endswith(b'\n') and pkg.digest(data[:-1])==pins[name],'audio profile mismatch')
        assets[name]=data[:-1]
    return assets


def pack_bytes(raw):
    driver_bytes(raw)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as archive:
        for name,data in sorted(raw.items()):
            entry=zipfile.ZipInfo(name)
            entry.create_system=3
            entry.external_attr=0o100644<<16
            archive.writestr(entry,data)
    return buf.getvalue()


def load_pack(path):
    path=Path(path).absolute()
    check(path.resolve()==path and path.is_file() and path.stat().st_size<32<<20,'invalid supplement path or size')
    with path.open('rb') as src:
        data=src.read(32<<20)
    check(pkg.digest(data)==PACK_SHA,'wrong or damaged L420D supplement')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        check(archive.namelist()==sorted(requests()),'supplement inventory')
        raw={name:archive.read(name) for name in archive.namelist()}
    driver_bytes(raw)
    return raw


def save_pack(path,raw):
    data=pack_bytes(raw)
    check(pkg.digest(data)==PACK_SHA,'supplement digest')
    if not os.path.lexists(path):
        with tempfile.TemporaryDirectory(dir=path.parent) as work:
            tmp=Path(work)/PACK_NAME
            tmp.write_bytes(data)
            check(load_pack(tmp)==raw,'supplement readback')
            os.link(tmp,path)
    check(load_pack(path)==raw,'existing supplement does not match')


def probe(name):
    return (pkg.ROOT/'probes'/name).read_bytes().replace(b'\r\n',b'\n').split(b'if __name__')[0]


def driver_check(export=False):
    src=probe('factory_readiness.py')+pkg.read('factory_uos.py').split(b'def identity(')[0]
    src+=b'\nrequested='+repr(requests()).encode()+b"""
checks=report()['checks']
need(all(checks[k]=='match' for k in ('kernel','board','uos_release')),'UOS only')
assets=vendor_files()
"""
    src+=b'print(json.dumps(assets))\n' if export else b'print(json.dumps(sorted(set(requested)-set(assets))))\n'
    compile(src,'driver-check','exec')
    return src


def enroll_code(staging=None,*,packed=False):
    requested={} if packed else requests()
    src=probe('factory_readiness.py')+pkg.read('factory_uos.py')+b'\nrequested='+repr(requested).encode()
    if staging is None:
        src+=b"\nprint(json.dumps(inspect(),sort_keys=True))\n"
    else:
        src+=b'\nbinding,stock,items='+repr(json.loads(json.dumps(staging,sort_keys=True))).encode()+b'\nstage()\n'
    compile(src,'factory-uos','exec')
    return src


def worker(info):
    apply=pkg.read('split_apply.py')
    check_src=pkg.read('split_check.py')
    size = info.get('size',kit.SIZE)
    check(type(size) is int and 0<size<1<<44 and size%4096==0,'disk capacity')
    offline = probe('partition-offline.py')
    check(offline.count(b'510740398080')==2,'capacity guard')
    offline = offline.replace(b'510740398080',str(size).encode())
    info = dict(info,size=size)
    src=b'\n'.join([offline,kit.worker(),
        kit.section(check_src,b'def protect(',b'def setup('),
        kit.section(apply,b'def nodes(',b'def publish(').replace(b'(0,2,5,8)',b'(0,5,8)'),
        b'info='+repr(dict(sorted(info.items()))).encode(),pkg.read('factory_session.py')])
    compile(src,'factory-live','exec')
    return src


def decode(value):
    return base64.b64decode(value,validate=True)


def assemble(state,stock,base,busy,controller,public,supplement=None,rows=None,*,internet=True):
    check(set(stock)==set(host.boot.FILES),'stock coverage')
    for path in (host.boot.KERNEL,host.boot.EFI+'/grubaa64.efi',host.boot.EFI+'/bootaa64.efi'):
        check(pkg.digest(stock[path])==host.BASELINE[path]['sha256'],'unsupported boot file')
    check(set(state['assets'])==(set(requests()) if supplement is None else set()),'hardware inventory')
    check(all(str(uuid.UUID(state[k]))==state[k] for k in ('root','boot','data','swap')) and
          len(set(state[k] for k in ('root','boot','data','swap')))==4,'filesystem identities')
    check(type(state['anchor'])==int and state['anchor']>2,'data root')
    table=decode(state['table'])
    menu=boot.menu(stock[host.boot.MENU],state['boot'],state['root'])
    assets=driver_bytes({k:decode(v) for k,v in state['assets'].items()} if supplement is None else supplement)
    hisi={k:assets.pop(k) for k in vendor_radio.HISI}
    assets[pkg.LIB+'busybox']=busy
    network=boot.network(assets,hisi,controller,public,rows)
    packages,plan=pkg.release(pkg.components(assets))
    payload,info=kit.payload(packages,plan,table,state['data'],str(uuid.uuid4()),str(uuid.uuid4()),
                             size=state['size'],parts=state['parts'],internet=internet)
    info.update(swap_id=state['swap'],bytes=kit.MEDIA[0],sha256=kit.MEDIA[1])
    cfg=dict(disk='sdd',parts=info['old'],anchor=state['anchor'],data=state['data'],swap=state['swap'],
             bytes=kit.MEDIA[0],sha256=kit.MEDIA[1],volume=info['volume'])
    entry,files=boot.maintenance(dict(cfg,recovery_parts=info['new']))
    code=worker(info)
    files.update({'factory22/'+name:item for name,item in payload.items()})
    files['factory22/session.py']=0o600,code
    pack=boot.split.maintenance.pack
    outputs={boot.BASE:base+network,boot.RAM:pack(entry,files),
             boot.DESKTOP:pack(*boot.independent(dict(cfg,parts=info['new'],internet=internet))),
             'grub/custom.cfg':menu}
    binding=pkg.digest(json.dumps(state,sort_keys=True).encode())
    hashes={k:pkg.digest(v) for k,v in stock.items()}
    items=[['jammy.squashfs',*kit.MEDIA]]+[[n,len(v),pkg.digest(v)] for n,v in outputs.items()]
    record=dict(binding=binding,stock=hashes,items=items,info=info,controller=controller,
                public=pkg.digest(public),worker=pkg.digest(code),packages=plan['packages'])
    if supplement is not None:
        record['supplement']=PACK_SHA
    return outputs,record


def staging_code(record):
    check('supplement' not in record or record['supplement']==PACK_SHA,'unsupported supplement')
    return enroll_code((record['binding'],record['stock'],record['items']),packed='supplement' in record)
