"""Controller for the enrolled Maintenance RAM boot. No unverified images or paths."""
import base64
import getpass
import json
import re
import shlex
import subprocess
import sys
import uuid

from lab.build import check
from scripts import migration_backup as mb, migration_plan as mp, partition_ram
from scripts.partition_stage import BOOTSTRAP

BASE=mb.archive.HERE


def folder_for(name):
    check(name and re.fullmatch(r'before-[a-z0-9_]+',name),'private archive name')
    root=mb.ROOT/name
    check(root.resolve()==root and root.is_dir() and root.is_relative_to(BASE/'references'),'archive location')
    return root


def inputs(folder,apply):
    expected,original=mb.enrollment()
    record=json.loads(mb.archive.unseal(folder/'enrollment.dpapi'))
    check(record['format']==mb.VERSION and record['expected']==expected and
          mb.archive.unseal(folder/'gpt.dpapi')==original,'different archive')
    if apply:
        check(dict(mb.metadata(folder),volumes=[])==record,'backup not verified')
    page=mb.archive.unseal(folder/'swap-page.dpapi')
    check(mb.ib.sha(page)==record['swap_page'] and str(uuid.UUID(record['session']))==record['session'],
          'session or swap mismatch')
    computed=mp.plan(mp.FULL)
    prior,=[p.parent for p in mb.archive.ROOT.glob('offline-*/gpt-eight.dpapi')]
    assets=dict(computed['assets'],before=mb.archive.unseal(prior/'final-v2.dpapi'),
                interim=computed['interim'],final=computed['menu'],swap=page,target=computed['table'])
    assets['kirin-recovery.gz']=computed['recovery']
    stock=json.loads(partition_ram.backup.unseal('manifest',partition_ram.backup.MANIFEST))['stock']
    plan=dict(stock={k:v['sha256'] for k,v in stock.items()},ids=record['identities'],
              parts=computed['shared']['parts'],new_hash=computed['shared']['table'],session=record['session'],
              assets={k:base64.b64encode(v).decode('ascii') for k,v in assets.items()})
    check(len(stock)>=7 and all(k.startswith('/boot/') and '..' not in k for k in stock),'stock list')
    return expected,plan


def assemble(expected,plan,apply):
    code='expected='+repr(expected)+'\nplan='+repr(plan)+'\n'
    code+=mb.ib.PROBE.read_text('utf8')+'\n'
    code+=(BASE/'trial/migration_copy.py').read_text('utf8')+'\n'
    code+=(BASE/'probes/migration_preflight.py').read_text('utf8')+'\n'
    if apply:
        code+=(BASE/'trial/migration_apply.py').read_text('utf8')+'\n'
    code+="""
os.umask(0o077)
os.chdir('/')
os.environ.clear()
os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',HOME='/root',LC_ALL='C')
try:
    with tempfile.TemporaryDirectory(dir='/run',prefix='pre-move-') as tmp:
        work=Path(tmp)
        inspect()
except BaseException as err:
    import traceback
    print('KIRIN preflight stopped',type(err).__name__,[s.lineno for s in traceback.extract_tb(err.__traceback__)][-5:],flush=True)
    raise SystemExit(1)
"""
    if apply:
        code+='launch()\n'
    compile(code,'migration','exec')
    check(len(code.encode())<1048576,'probe size')
    return code.encode()


def send(ssh,cwd,name,apply):
    check(sys.stdin.isatty(),'interactive console')
    folder=folder_for(name)
    expected,plan=inputs(folder,apply)
    code=assemble(expected,plan,apply)
    if apply:
        check(not (folder/'started.dpapi').exists(),'do not replay')
        mb.archive.seal(folder/'started.dpapi',json.dumps(dict(plan=plan,code=mb.ib.sha(code))).encode())
    cmd=('grep -qw kirin_data_check /proc/cmdline && test -b /dev/sdd8 && '+mb.inspect_boot.SUDO+
         '-- /usr/bin/unshare --mount --propagation private -- /usr/bin/python3 -ISBu -c '+
         shlex.quote(BOOTSTRAP)+' '+mb.ib.sha(code)+' '+str(len(code)))
    pw=getpass.getpass('Maintenance '+('migration' if apply else 'read-only preview')+' (hidden): ')
    with subprocess.Popen([*ssh,cmd],cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        try:
            proc.stdin.write(pw.encode()+b'\n'+code)
            del pw
            proc.stdin.close()
            last=None
            for line in proc.stdout:
                if line.startswith(b'KIRIN ') and len(line)<180:
                    print(line.decode('ascii').strip(),flush=True)
                    last=line.strip()
            result=b'KIRIN migration verified' if apply else b'KIRIN read only migration checks passed'
            check(proc.wait(timeout=60)==0 and last==result,'incomplete report, inspect state before any action')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if apply:
        mb.archive.seal(folder/'finished.dpapi',mb.ib.sha(code).encode())
