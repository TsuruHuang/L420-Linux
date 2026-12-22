"""Install one new, verified empty volume and an opt-in menu entry. No reboot."""
from functools import lru_cache
import json
import os
import re
import shlex
import subprocess
import sys
import win32crypt

from lab.build import LAB,check
from scripts import jammy_disk_check as audit, trial_host as host, inspect_boot, collect, system_host
from trial import jammy_disk_build as field
from trial.system_build import replace

CACHE = audit.CACHE
GATES = ('normal','geometry','swap','anchor','digest','identity','capacity')


def menu(old):
    check(collect.digest(old)==audit.MENU and old.count(b'menuentry ')==11,'not the reviewed menu')
    entry=old[old.rindex(b'menuentry '):]
    entry=replace(entry,b'Ubuntu 22.04 WiFi Retry RAM',b'Ubuntu 22.04 Desktop')
    entry=replace(entry,b"'kirin-retry'",b"'kirin-disk'")
    entry=replace(entry,b'/kirin-retry.gz',b'/kirin-disk.gz')
    entry=replace(entry,field.retry.FLAGS.encode(),field.FLAGS.encode())
    check(b' noresume ' in entry and b'initrd /kirin-ubuntu-net.gz /kirin-disk.gz' in entry and
          16384<len(old+entry)<18432,'entry')
    return old+entry


def program(source):
    source=replace(source,'kirin-retry.gz','kirin-disk.gz',2)
    source=replace(source,"data.count(b'menuentry ')==11","data.count(b'menuentry ')==12")
    source=replace(source,'len(new) < 16384','len(new) < 18432')
    source=replace(source,"14336<after['size']<16384","16384<after['size']<18432")
    check(len(shlex.quote(source))<7600,'command length')
    compile(source,'menu','exec')
    return source


def blank():
    data=json.loads((CACHE/'blank.json').read_text())
    blob=(CACHE/'blank.z').read_bytes()
    check(data['capacity']==32<<30 and len(blob)<8<<20 and collect.digest(blob)==data['packed'],'blank')
    return data,blob


@lru_cache(maxsize=1)
def candidate(folder):
    prior,_,old=audit.previous.prepare(folder)
    check(win32crypt.CryptUnprotectData((CACHE/'eleven.dpapi').read_bytes(),None,None,None,1)[1]==old,'backup')
    updated=menu(old)
    device=json.loads(system_host.MANIFEST.read_text())['device']
    size,digest=audit.previous.ram.plan.shape.PIN
    info,_=blank()
    check(info['volume'] not in [device[k] for k in ('data','swap','home','system')],'duplicate')
    cfg=dict(device,bytes=size,sha256=digest,volume=info['volume'],capacity=info['capacity'])
    base=field.ram.native.system.home.base()
    check(collect.digest(base)==prior['keep']['kirin-ubuntu-net.gz'],'base changed')
    archive=field.pack(*field.parts(cfg,base))
    keep=dict(prior['keep'])
    keep['kirin-retry.gz']=prior['image']['sha256']
    describe=audit.previous.ram.plan.previous.describe
    desc=dict(stock=prior['stock'],keep=keep,before=prior['menu'],image=describe(archive),menu=describe(updated))
    check(1000<len(archive)<500000 and len(json.dumps(desc))<8100,'descriptor')
    return desc,archive,updated,field.signature(cfg,base)


def prepare(folder):
    info,archive,updated,proof=candidate(folder)
    ev=json.loads((LAB.parent/'evidence/jammy-disk.json').read_text())
    check(ev['signature']==proof and ev['menu']==info['menu'] and ev['image']==info['image']
          and ev['passed']==list(GATES) and ev['two_clean_shutdowns'] and ev['saved_and_reconnected']
          and ev['guards_unchanged'] and ev['blank_sha256']==blank()[0]['digest'],'missing VM evidence')
    return info,archive,updated


def provision():
    src=system_host.program().split('def verify(')[0]+(LAB.parent/'trial/jammy_enroll.py').read_text()
    check(len(shlex.quote(src))<7600 and 'mke2fs' not in src and 'mount(' not in src,'provision')
    compile(src,'enrollment','exec')
    return src


def stage(target,secret):
    data,blob=blank()
    device=json.loads(system_host.MANIFEST.read_text())['device']
    payload=dict(blank=data,menu=audit.MENU,protected=[device[k] for k in ('system','home','swap','data')],
                 layout={k:device[k] for k in ('disk','parts','anchor','data','swap','size')})
    content=json.dumps(payload).encode()
    check(len(content)<4000,'request')
    env=dict(os.environ,SSH_ASKPASS=(collect.ROOT/'scripts/askpass.sh').as_posix(),
             SSH_ASKPASS_REQUIRE='force',DISPLAY='local:0',KIRIN_ONESHOT=secret)
    remote=inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(provision())
    args=[collect.program('ssh',True),*collect.OPTIONS,'-o','PreferredAuthentications=password',
          '-o','ForwardX11=no','-o','ControlPath=none','-T',target,remote]
    result=subprocess.run(args,env=env,input=secret.encode()+b'\nKIRIN-EMPTY\n'+content+b'\n'+blob,
                          capture_output=True,timeout=1200)
    error=re.search(rb'^KIRIN-EMPTY-FAIL ([a-zA-Z ]{1,40})$',result.stdout,re.M)
    check(result.returncode==0 and result.stdout.splitlines().count(b'KIRIN-EMPTY-OK')==1,
          error[1].decode() if error else 'stage status uncertain')


def run(mode,folder,target,secret):
    journal=CACHE/'progress.json'
    info,_,_=prepare(folder)
    def mark(step):
        print(step,flush=True)
        journal.write_text(json.dumps(dict(utc=collect.timestamp(),step=step)))
    if mode=='install':
        mark('preflight')
        audit.preflight(target,secret)
        mark('allocating and checking new image')
        stage(target,secret)
        mark('new image verified, appending menu')
        host.operate(target,secret,'install',folder,'jammy-disk')
    if mode=='remove':
        host.operate(target,secret,'remove',folder,'jammy-disk')
        host.operate(target,secret,'verify',folder,'jammy-retry')
        mark('previous menu restored, image retained')
        return
    mark('checking installed menu')
    host.operate(target,secret,'verify',folder,'jammy-disk')
    audit.previous.ram.transfer(target,secret,'check',info['menu']['sha256'])
    mark('menu verified, reboot not requested')


if __name__=='__main__':
    from scripts import jammy_disk_host as canonical
    folder,=[p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    mode,=sys.argv[1:]
    check(mode in ('plan','install','verify','remove'),'mode')
    host.remote_program('jammy-disk')
    provision()
    if mode=='plan':
        desc,_,_,proof=canonical.candidate(folder)
        print(json.dumps(dict(signature=proof,menu=desc['menu'],image=desc['image'])))
    else:
        try:
            canonical.run(mode,folder,*audit.login())
        except (Exception,SystemExit) as exc:
            reason=str(exc) if isinstance(exc,(SystemExit,ValueError)) else type(exc).__name__
            if not re.fullmatch('[a-zA-Z0-9 .():_-]{1,130}',reason):
                reason=type(exc).__name__
            (CACHE/'error.json').write_text(json.dumps(dict(utc=collect.timestamp(),reason=reason)))
            print('Stopped. Do not reboot or repeat.')
            sys.exit(1)
