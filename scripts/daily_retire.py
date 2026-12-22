"""Retire only the Daily entry on the post-migration Independent layout."""
import getpass
import io
import json
import re
import shlex
import subprocess
import sys
import tarfile

from lab.build import check
from scripts import independent_backup as ib, jammy_daily_archive, migration_backup as mb
from scripts import migration_plan as plan, inspect_boot
from scripts.partition_stage import BOOTSTRAP

DROP = ('kirin-daily.gz','kirin-daily8.gz','kirin-daily8-r1.gz')
START = 'daily-retire-started.dpapi'
DONE = 'daily-retired.dpapi'


def reduced(menu):
    head, independent, daily, station, rescue = menu.split(b'menuentry ')
    for block, title in zip((independent,daily,station,rescue),
            (b'22.04 Independent',b'22.04 Daily',b'24.04 GNOME Desktop',b'22.04 Maintenance RAM')):
        check(block.startswith(b"'Ubuntu "+title+b"'") and block.endswith(b'\n}\n')
              and block.count(b' noresume ')==1, 'menu order')
    check(daily.split().count(b'kirin_daily')==1 and all(n in daily for n in
          (b'/kirin-daily.gz',b'/kirin-daily8-r1.gz')), 'Daily signature')
    out=b'menuentry '.join((head,independent,station,rescue))
    check(b'kirin-daily' not in out and b'kirin_daily' not in out
          and out.count(b'menuentry ')==3 and b'set default' not in out, 'references remain')
    return out


def active_boot(folder, boot, menu):
    if not (folder/START).exists():
        check(not (folder/DONE).exists(),'unexpected retirement record')
        return boot
    ticket=ib.archive.unseal(folder/START)
    record=json.loads(ticket)
    after=reduced(menu)
    check(ib.archive.unseal(folder/DONE)==ib.sha(ticket).encode()
          and record['before']==ib.sha(menu) and record['after']==ib.sha(after)
          and record['removed']=={k:boot['/'+k] for k in DROP}, 'incomplete retirement')
    out=dict(boot)
    for name in DROP:
        del out['/'+name]
    out['/grub/custom.cfg']=ib.sha(after)
    return out


def specification():
    f,=mb.ROOT.glob('before-*/finished.dpapi')
    folder=f.parent
    meta=mb.metadata(folder)
    check(ib.archive.unseal(f)==json.loads(ib.archive.unseal(folder/'started.dpapi'))['code'].encode(),
          'migration unfinished')
    assets=plan.plan(plan.FULL)
    menu=assets['menu']
    after=reduced(menu)
    boot=dict(meta['expected']['boot'])
    boot.update({'/'+k:ib.sha(v) for k,v in assets['assets'].items()})
    boot['/grub/custom.cfg']=ib.sha(menu)
    boot['/kirin-recovery.gz']=ib.sha(assets['recovery'])
    old,=ib.archive.ROOT.glob('offline-*/kirin-daily8.gz.dpapi')
    removed={k:boot['/'+k] for k in DROP}
    check(ib.sha(ib.archive.unseal(old))==removed[DROP[1]] and
          ib.sha(assets['assets'][DROP[2]])==removed[DROP[2]],'missing backup layers')
    jammy_daily_archive.unseal(DROP[0],removed[DROP[0]])
    raw=plan.members(assets['assets']['kirin-check8-r1.gz'])[1]['system.tar'][1]
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as tar:
        cfg=json.load(tar.extractfile('etc/kirin/preview.json'))
        ram=tar.extractfile('usr/local/sbin/kirin-system').read()
        check(all(item in ram for item in (b"private(profile/'ubuntu', 1000)", b'jammy.squashfs',
                  b"profile/'account'", b'previous = account()')), 'unexpected maintenance dependencies')
    shared=dict(assets['shared'],inode=meta['identities']['shared_inode'])
    check(all(cfg[k]==shared[k] for k in ('parts','anchor','swap','data')),'maintenance mismatch')
    return folder,dict(before=ib.sha(menu),after=ib.sha(after),removed=removed,boot=boot,
                       shared=shared,media=cfg['sha256'],media_size=cfg['bytes'],boot_uuid=meta['identities']['2'])


def source(spec, mode, snapshot):
    check(mode in ('check','apply','audit'),'mode')
    code=(ib.archive.HERE/'trial/daily_retire.py').read_text('utf8')
    code+='\nmain'+repr((spec,mode,snapshot))+'\n'
    compile(code,'daily-retire','exec')
    return code.encode()


def send(ssh,cwd,mode):
    check(sys.stdin.isatty(),'interactive only')
    folder,spec=specification()
    preview=folder/'daily-retire-preview.dpapi'
    start=folder/START
    if mode!='audit':
        check(not start.exists() and not (folder/DONE).exists(),'inspect state, never replay')
        ib.live_enrollment()
    saved=json.loads(ib.archive.unseal(preview)) if mode=='apply' else None
    code=source(spec,mode,saved)
    cmd=('grep -qw kirin_partition /proc/cmdline && '+inspect_boot.SUDO+
         '-- /usr/bin/python3 -ISBu -c '+shlex.quote(BOOTSTRAP)+' '+ib.sha(code)+' '+str(len(code)))
    pw=getpass.getpass('Independent Daily '+mode+' (hidden): ')
    if mode=='apply':
        ticket=dict(before=spec['before'],after=spec['after'],removed=spec['removed'],
                    source=ib.sha(code),snapshot=saved)
        ib.archive.seal(start,json.dumps(ticket).encode())
    r=subprocess.run([*ssh,cmd],cwd=cwd,input=pw.encode()+b'\n'+code,capture_output=True,timeout=480)
    del pw
    for ln in r.stdout.splitlines():
        if ln.startswith(b'DAILY ') and len(ln)<155:
            print(ln.decode('ascii'),flush=True)
    check(r.returncode==0 and r.stdout.splitlines()[-1:]==[b'DAILY '+mode.encode()+b' verified'],
          'inspect private state before further work')
    if mode=='check':
        manifest,=[s[5:] for s in r.stdout.splitlines() if s.startswith(b'SNAP ')]
        check(re.fullmatch(r'[a-f0-9]{64}',json.loads(manifest)['tree']),'snapshot')
        if not preview.exists():
            ib.archive.seal(preview,manifest)
        check(ib.archive.unseal(preview)==manifest,'changed preview')
    if mode=='apply':
        ib.archive.seal(folder/DONE,ib.sha(ib.archive.unseal(start)).encode())
        ib.live_enrollment()
