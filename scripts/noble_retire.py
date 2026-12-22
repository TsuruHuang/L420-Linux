"""One-time cleanup inside the paired desktop volumes, with mandatory RAM rehearsal."""
import getpass
import json
import re
import subprocess
import sys

from lab.build import check
from scripts import noble_preserve as backup, noble_media, independent_backup as ib
from scripts.noble_preserve import ROOT, archive

PREVIEW=ROOT/'rehearsed.dpapi'
START=ROOT/'retire-started.dpapi'
END=ROOT/'retire-completed.dpapi'
MANIFEST=ROOT/'verified.dpapi'


def program():
    base=backup.helper().split('def preserve(proof):')[0]
    # Exclude the old generic image estimator and marker reader. All resize commands
    # below use only the fixed scratch filename and a checked private working directory.
    base=base[:base.index('def markers(')]+base[base.index('def ram_only('):]
    return base+(archive.HERE/'trial/noble_retire.py').read_text('utf8')


def payload(mode):
    check(mode in ('inspect','rehearse','retire','audit'),'mode')
    _,proof=backup.enrollment()
    code=program()
    saved=None
    rows={'system':{},'home':{}}
    signed=dict(probe=ib.sha(code.encode()))
    if mode!='inspect':
        manifest=archive.unseal(MANIFEST)
        signed['backup']=ib.sha(manifest)
        entries=json.loads(manifest)
        check(backup.check_pair(entries)==proof,'backup identity')
        rows={row['kind']:dict(stamp=row['stamp'],digest=row['digest']) for row in entries}
        if mode!='audit':
            check(not START.exists() and not END.exists(),'already started, inspect')
        if mode!='rehearse':
            preview=json.loads(archive.unseal(PREVIEW))
            check(preview['signed']==signed,'different rehearsal')
            saved=preview['saved']
        if mode=='audit':
            check(archive.unseal(END)==ib.sha(archive.unseal(START)).encode(),'inspect unfinished cleanup')
    noble_media.signed()
    layers={name:(v[1],v[2]) for name,v in noble_media.LAYERS.items()}
    code+='\nrun'+repr((mode,proof,rows,layers,saved))+'\n'
    return code.encode(),signed


def send(ssh,cwd,mode):
    check(sys.stdin.isatty(),'interactive input')
    raw,signed=payload(mode)
    cmd=backup.command(raw)
    pw=getpass.getpass('Independent '+mode+' (hidden): ')
    if mode=='retire':
        check(not START.exists() and not END.exists(),'no replay')
        archive.seal(START,json.dumps(dict(code=ib.sha(raw),signed=signed)).encode())
    result=None
    last=None
    with subprocess.Popen([*ssh,cmd],cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as p:
        try:
            p.stdin.write(pw.encode()+b'\n'+raw)
            del pw
            p.stdin.close()
            for line in p.stdout:
                if line.startswith(b'NOBLE ') and len(line)<160:
                    last=line.strip()
                    print(last.decode('ascii'),flush=True)
                elif line.startswith(b'RESULT ') and len(line)<1024 and mode=='rehearse':
                    result=json.loads(line[7:])
            check(p.wait(timeout=60)==0 and last==b'NOBLE '+mode.encode()+b' passed',
                  'inspect before further work')
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    if mode=='rehearse':
        check(result and all(re.fullmatch(r'[0-9a-f]{64}',result[k][1]) for k in ('system','home')),
              'retained comparison missing')
        row=json.dumps(dict(saved=result,signed=signed)).encode()
        if not PREVIEW.exists():
            archive.seal(PREVIEW,row)
        check(archive.unseal(PREVIEW)==row,'preview changed')
    if mode=='retire':
        archive.seal(END,ib.sha(archive.unseal(START)).encode())
