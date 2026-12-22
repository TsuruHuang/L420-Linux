"""Private encrypted rollback pair for this machine, including allocated data and metadata."""
import getpass
import io
import json
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import uuid

from lab.build import check
from scripts import independent_backup as ib, inspect_boot, migration_plan as mp, partition_backup as archive
from scripts.partition_stage import BOOTSTRAP

ROOT = ib.ROOT.parent/'noble-preserve'
CLEAN = ROOT/'clean-pair'
PAIR = (('system',32),('home',16))
BASE = archive.HERE/'probes/noble_capacity.py'


def enrollment():
    """Read the backup-time configuration, even after the verified 6+2 switch."""
    e,_=ib.live_enrollment()
    a=mp.plan(mp.FULL)['assets']['kirin-station8-r1.gz']
    check(e['daily_retired'],'expected three-entry menu')
    if ib.sha(a)!=e['boot']['/kirin-station8-r1.gz']:
        from scripts import noble_compact as compact
        prior={**e['boot'],'/'+compact.LAYER:ib.sha(a)}
        check(compact.current_boot(prior)==e['boot'] and
              archive.unseal(CLEAN/'layer-original.dpapi')==a,'station backup identity')
    with tarfile.open(fileobj=io.BytesIO(mp.members(a)[1]['station8.tar'][1]),mode='r:') as t:
        cfg=json.load(t.extractfile('etc/kirin/home.json'))
    check(cfg['system_size']==32<<30 and cfg['size']==16<<30 and cfg['parts']==e['parts'],'profile')
    return cfg,ib.sha(json.dumps([cfg[k] for k in ('anchor','system','home')]).encode())


def helper():
    check(ib.sha(BASE.read_text('utf8').encode())==
          '4f73dea94979b048a2e6122508562a89db45704c19630e363cf6ef3807e394f7','probe version')
    return BASE.read_text('utf8').split('def tree_sizes(')[0] + (
        archive.HERE/'trial/noble_preserve.py').read_text('utf8')


def command(code):
    compile(code,'kirin-stage','exec')
    return ('grep -qw kirin_partition /proc/cmdline && '+inspect_boot.SUDO+
            '-- /usr/bin/python3 -ISBu -c '+shlex.quote(BOOTSTRAP)+' '+ib.sha(code)+' '+str(len(code)))


def check_pair(entries,full=False,folder=ROOT):
    cfg,proof=enrollment()
    check(folder in (ROOT,CLEAN) and folder.resolve()==folder and folder.is_relative_to(archive.HERE/'references')
          and len(entries)==2,'private pair')
    for row,(kind,n) in zip(entries,PAIR):
        spec=row['spec']
        check(row['kind']==kind and spec['number']==n and spec['size']==row['stamp'][2]==n<<30
              and re.fullmatch('[a-f0-9]{64}',row['digest']) and 0<spec['count']<2048
              and len(list(folder.glob(str(n)+'-*.dpapi')))==spec['count'],'incomplete image')
        if full:
            decoded=ib.Decoded()
            archive.unpack(folder,spec,decoded)
            check(decoded.digest.hexdigest()==row['digest'] and
                  decoded.header[1128:1144]==uuid.UUID(cfg[kind]).bytes,'decoded copy differs')
    return proof


def capture(ssh,cwd,clean=False):
    _,proof=enrollment()
    check(not (CLEAN/'compact-activate-started.dpapi').exists(),'capture requires original image sizes')
    folder=CLEAN if clean else ROOT
    check(sys.stdin.isatty() and folder.resolve()==folder and folder.is_relative_to(archive.HERE/'references')
          and (not folder.exists() or not any(folder.iterdir()))
          and shutil.disk_usage(folder.parent).free > 64<<30,'new private target')
    src=helper()
    if clean:
        from scripts import noble_retire as old
        check(archive.unseal(old.END)==ib.sha(archive.unseal(old.START)).encode(),'cleanup not complete')
        check(src.count('(1710424,727317)')==1,'different bitmap check')
        src=src.replace('(1710424,727317)','(624740,258483)')
    code=(src+'\npreserve('+repr(proof)+')\n').encode()
    cmd=command(code)
    pw=getpass.getpass('Independent backup (hidden): ')
    folder.mkdir(exist_ok=True)
    check(not any(folder.iterdir()),'folder changed')
    entries=[]
    with subprocess.Popen([*ssh,cmd],cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as p:
        try:
            p.stdin.write(pw.encode()+b'\n'+code)
            del pw
            p.stdin.close()
            for kind,n in PAIR:
                if p.stdout.readline(32)!=b'NOBLE-READY\n':
                    print('Probe line numbers',re.findall(rb'File "kirin-stage", line (\d+)',p.stderr.read(4096)))
                    raise ValueError('inspect incomplete transfer')
                size=int.from_bytes(archive.read_exact(p.stdout,4),'big')
                check(0<size<1024,'snapshot length')
                row=json.loads(archive.read_exact(p.stdout,size))
                check(row['kind']==kind and row['stamp'][2]==n<<30,'order')
                row['spec']=archive.receive(p.stdout,folder,n,n<<30)
                archive.seal(folder/(kind+'.dpapi'),json.dumps(row).encode())
                entries.append(row)
                print('Received',kind,row['spec']['compressed']>>20,'MiB',flush=True)
            check(p.stdout.readline(32)==b'NOBLE-END\n' and not p.stdout.read(1)
                  and p.wait(timeout=60)==0,'incomplete pair')
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    check(check_pair(entries,True,folder)==proof,'identity')
    archive.seal(folder/'verified.dpapi',json.dumps(entries).encode())
    check(json.loads(archive.unseal(folder/'verified.dpapi'))==entries,'manifest')
    print('Both archives decoded and verified.',flush=True)
