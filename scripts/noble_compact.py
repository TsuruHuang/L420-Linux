"""Enrolled 6+2 GiB GNOME pair. Keep the previous pair until separate readback."""
import getpass
import io
import json
import subprocess
import sys
import tarfile
from lab.build import check
from scripts import independent_backup as ib, migration_plan as mp, migration_backup as mb
from scripts import noble_preserve as backup, noble_retire as previous, jammy_daily_archive
from trial import split_build

ROOT=backup.CLEAN
arc=ib.archive
LAYER='kirin-station8-r1.gz'
SIZES={'system':6<<30,'home':2<<30}
MODES=('check','stage','activate','audit','release')


def mark(mode,started=False):
    return ROOT/('compact-'+mode+('-started' if started else '')+'.dpapi')


def configuration(blob):
    files=mp.members(blob)[1]
    check(set(files)=={'station8-init','station8.tar'},'boot layer shape')
    with tarfile.open(fileobj=io.BytesIO(files['station8.tar'][1]),mode='r:') as t:
        key='etc/kirin/home.json'
        check(t.getnames()==[key] and t.getmember(key).mode==0o600,'station override')
        cfg=json.load(t.extractfile(key))
    return files['station8-init'],cfg


def revised(old,reserve):
    loader,cfg=configuration(old)
    check(cfg['parts']==mp.layout(mp.FULL) and cfg['disk']=='sdd' and
          (cfg['system_size'],cfg['size'])==(32<<30,16<<30),'original sizes')
    updated=dict(cfg,system_size=SIZES['system'],size=SIZES['home'])
    new=split_build.station(updated,reserve)
    check(configuration(new)==(loader,updated),'only size fields may change')
    return new


def current_boot(boot):
    if not mark('activate',True).exists():
        check(not mark('activate').exists(),'missing activation record')
        return boot
    ticket=arc.unseal(mark('activate',True))
    result=json.loads(arc.unseal(mark('activate')))
    before=arc.unseal(ROOT/'layer-original.dpapi')
    after=arc.unseal(ROOT/'layer-compact.dpapi')
    record=json.loads(ticket)
    check(result['ticket']==ib.sha(ticket) and boot['/'+LAYER]==ib.sha(before)==record['before']
          and ib.sha(after)==record['after'] and configuration(after)==(
              configuration(before)[0],dict(configuration(before)[1],system_size=6<<30,size=2<<30)),
          'incomplete GNOME switch')
    return {**boot,'/'+LAYER:ib.sha(after)}


def program():
    # Include read-only inventory, private RAM resizing and file verification only.
    raw=previous.program()
    daily=(arc.HERE/'trial/daily_retire.py').read_text('utf8')
    return (raw[:raw.index('def scope(')]+raw[raw.index('def directory_times_only('):raw.index('def clean(')]
            +raw[raw.index('def minimum('):raw.index('def live_image(')].rsplit('@contextlib.contextmanager',1)[0]
            +raw[raw.index('def views('):raw.index('def run(mode,')]
            +daily[daily.index('def call('):daily.index('def signature(')]
            +daily[daily.index('def ready('):daily.index('def check_boot(')]
            +(arc.HERE/'trial/noble_compact.py').read_text('utf8'))


def inputs(mode):
    check(mode in MODES,'mode')
    live,_=ib.live_enrollment()
    check(live['daily_retired'] and live['profile']=='compact-r1','wrong desktop layout')
    target=mp.plan(mp.FULL)
    old=target['assets'][LAYER]
    cfg=configuration(old)[1]
    reserve=jammy_daily_archive.unseal('kirin-reserve.gz',live['boot']['/kirin-reserve.gz'])
    new=revised(old,reserve)
    # Compression headers may vary between Python versions. Use the sealed bytes once staged.
    if (ROOT/'layer-compact.dpapi').exists():
        stored=arc.unseal(ROOT/'layer-compact.dpapi')
        check(configuration(stored)==configuration(new) and arc.unseal(ROOT/'layer-original.dpapi')==old,
              'unexpected saved layer')
        new=stored
    post=mode in ('audit','release')
    check(live['boot']['/'+LAYER]==ib.sha(new if post else old),'wrong active layer')
    menu=previous_menu(target['menu'])
    check(live['boot']['/grub/custom.cfg']==ib.sha(menu) and menu.count(('/'+LAYER).encode())==1,
          'wrong active menu')
    finish,=mb.ROOT.glob('before-*/finished.dpapi')
    meta=mb.metadata(finish.parent)
    proof=ib.sha(json.dumps([cfg[k] for k in ('anchor','system','home')]).encode())
    check(arc.unseal(previous.END)==ib.sha(arc.unseal(previous.START)).encode(),'incomplete cleanup')
    keep=json.loads(arc.unseal(previous.PREVIEW))['saved']
    check(keep['system'][0]==53742 and keep['home'][0]==524,'preserved files')
    spec=dict(old=old,new=new,proof=proof,boot={**live['boot'],'/'+LAYER:ib.sha(old)},
              shared=dict(target['shared'],inode=meta['identities']['shared_inode']),
              boot_uuid=meta['identities']['2'],keep=keep,original={},prior={})
    if mode!='check':
        entries=json.loads(arc.unseal(ROOT/'verified.dpapi'))
        if not post:
            check(backup.check_pair(entries,folder=ROOT)==proof,'wrong archive')
        spec['original']={row['kind']:{k:row[k] for k in ('stamp','digest')} for row in entries}
        check(list(spec['original'])==['system','home'],'pair')
        prior=MODES[MODES.index(mode)-1]
        obj=json.loads(arc.unseal(mark(prior)))
        check(obj['worker']==ib.sha(program().encode()) and obj['after']==ib.sha(new),'worker changed')
        spec['prior']=obj['state']
    return spec


def previous_menu(raw):
    from scripts.daily_retire import reduced
    return reduced(raw)


def send(ssh,cwd,mode):
    check(sys.stdin.isatty() and ROOT.resolve()==ROOT and ROOT.is_relative_to(arc.HERE/'references'),
          'private interactive session')
    check(not mark(mode,True).exists() and not mark(mode).exists(),'inspect, do not replay')
    spec=inputs(mode)
    src=program()
    code=(src+'\ncompact'+repr((mode,spec))+'\n').encode()
    cmd=backup.command(code)
    ticket=dict(before=ib.sha(spec['old']),after=ib.sha(spec['new']),code=ib.sha(code),
                worker=ib.sha(src.encode()))
    if mode=='stage':
        for name,value in [('original',spec['old']),('compact',spec['new'])]:
            f=ROOT/('layer-'+name+'.dpapi')
            if not f.exists():
                arc.seal(f,value)
            check(arc.unseal(f)==value,'rollback config')
    password=getpass.getpass('Independent compact '+mode+' (hidden): ')
    if mode in ('stage','activate','release'):
        arc.seal(mark(mode,True),json.dumps(ticket).encode())
    result=None
    last=None
    with subprocess.Popen([*ssh,cmd],cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(password.encode()+b'\n'+code)
            del password
            proc.stdin.close()
            for line in proc.stdout:
                if line.startswith(b'NOBLE ') and len(line)<170:
                    last=line.strip()
                    print(last.decode('ascii'),flush=True)
                elif line.startswith(b'PROOF ') and len(line)<6000:
                    result=json.loads(line[6:])
            check(proc.wait(timeout=60)==0 and last==b'NOBLE '+mode.encode()+b' passed'
                  and result is not None,'inspect state before any next operation')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if mark(mode,True).exists():
        ticket['ticket']=ib.sha(arc.unseal(mark(mode,True)))
    ticket['state']=result
    raw=json.dumps(ticket).encode()
    arc.seal(mark(mode),raw)
    check(arc.unseal(mark(mode))==raw,'private readback')
    if mode in ('activate','audit','release'):
        check(ib.live_enrollment()[0]['boot']['/'+LAYER]==ib.sha(spec['new']),'new backup profile')
