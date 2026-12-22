"""Only append or retract the supervised existing desktop. Never install or reboot."""
from functools import lru_cache
import json
import shlex
import sys
import win32crypt
from lab.build import LAB, check
from scripts import jammy_disk_host as prev, trial_host as host, collect, inspect_boot, jammy_close_volume as volume
from trial import jammy_close_build as field
from trial.system_build import replace

MENU='a3cda7e39751f8a323276e953d03fa7ec476cebb32e69956e8ae0c78c4bfcfb0'


def menu(old):
    check(collect.digest(old)==MENU and old.count(b'menuentry ')==12,'previous menu')
    entry=old[old.rindex(b'menuentry '):]
    entry=replace(entry,b'Ubuntu 22.04 Desktop',b'Ubuntu 22.04 Guarded Desktop')
    entry=replace(entry,b"'kirin-disk'",b"'kirin-close'")
    entry=replace(entry,b'/kirin-disk.gz',b'/kirin-close.gz')
    entry=replace(entry,field.old.FLAGS.encode(),field.FLAGS.encode())
    check(b' noresume ' in entry and b'initrd /kirin-ubuntu-net.gz /kirin-close.gz' in entry and
          18000<len(old+entry)<20000,'entry')
    return old+entry


def program(source):
    source=replace(source,'kirin-disk.gz','kirin-close.gz',2)
    source=replace(source,"data.count(b'menuentry ')==12","data.count(b'menuentry ')==13")
    source=replace(source,'len(new) < 18432','len(new) < 20000')
    source=replace(source,"16384<after['size']<18432","18000<after['size']<20000")
    check(len(shlex.quote(source))<7600,'command length')
    compile(source,'menu','exec')
    return source


@lru_cache(maxsize=1)
def candidate(folder):
    prior,_,old=prev.prepare(folder)
    updated=menu(old)
    device=json.loads(prev.system_host.MANIFEST.read_text())['device']
    size,digest=prev.audit.previous.ram.plan.shape.PIN
    info,_=prev.blank()
    cfg=dict(device,bytes=size,sha256=digest,volume=info['volume'],capacity=info['capacity'])
    base=field.old.ram.native.system.home.base()
    check(collect.digest(base)==prior['keep']['kirin-ubuntu-net.gz'],'base changed')
    archive=field.pack(*field.parts(cfg,base))
    keep=dict(prior['keep'])
    keep['kirin-disk.gz']=prior['image']['sha256']
    describe=prev.audit.previous.ram.plan.previous.describe
    desc=dict(stock=prior['stock'],keep=keep,before=prior['menu'],image=describe(archive),menu=describe(updated))
    check(1000<len(archive)<500000 and len(json.dumps(desc))<8100,'descriptor')
    return desc,archive,updated,field.signature(cfg,base)


def prepare(folder):
    info,archive,updated,proof=candidate(folder)
    evidence=json.loads((LAB.parent/'evidence/jammy-close.json').read_text())
    check(evidence['signature']==proof and evidence['menu']==info['menu'] and evidence['image']==info['image']
          and evidence['lab']==['reboot','poweroff'],'exit evidence')
    return info,archive,updated


def run(mode,folder):
    target,secret=prev.audit.login()
    runner=inspect_boot.command_runner(target,secret,timeout=600)
    host.verify_return(runner,folder)
    info,_,updated=prepare(folder)
    print('Controller verified.',flush=True)
    if mode=='install':
        volume.verify(runner)
        check(b'KIRIN-AC' in runner('grep -qsx 1 /sys/class/power_supply/*/online && echo KIRIN-AC'),'power')
        host.operate(target,secret,'verify',folder,'jammy-disk')
        path=prev.CACHE/'twelve.dpapi'
        old=updated[:info['before']['size']]
        check(collect.digest(old)==MENU,'backup source')
        if not path.exists():
            with path.open('xb') as f:
                f.write(win32crypt.CryptProtectData(old,'Jammy 12',None,None,None,1))
        check(win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,1)[1]==old,'backup')
        print('Twelve entries backed up.',flush=True)
        host.operate(target,secret,'install',folder,'jammy-close')
    if mode=='remove':
        host.operate(target,secret,'remove',folder,'jammy-close')
        host.operate(target,secret,'verify',folder,'jammy-disk')
        return
    host.operate(target,secret,'verify',folder,'jammy-close')
    volume.verify(runner)
    print('Verified. No reboot requested.')


if __name__=='__main__':
    from scripts import jammy_close_host as canonical
    folder,=[p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    mode,=sys.argv[1:]
    check(mode in ('install','verify','remove','plan'),'mode')
    host.remote_program('jammy-close')
    if mode=='plan':
        desc,_,_,proof=canonical.candidate(folder)
        print(json.dumps(dict(signature=proof,menu=desc['menu'],image=desc['image'])))
    else:
        canonical.run(mode,folder)
