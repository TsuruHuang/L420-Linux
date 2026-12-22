"""Private one-use maintenance controller. Not shipped in the public installer."""
import getpass
import json
import re
import shlex
import subprocess
import sys
import uuid
from scripts import partition_stage, return_seven as bridge
from scripts.return_seven import check, store, ib, fi

def program(rec,e,parts,items,session):
    pkg=fi.prep.pkg
    section=fi.prep.kit.section
    chk=pkg.read('split_check.py')
    app=pkg.read('split_apply.py')
    parser=(pkg.ROOT/'scripts/partition_plan.py').read_bytes().replace(b'\r\n',b'\n')
    pre=ib.PROBE.read_bytes().replace(b'\r\n',b'\n').split(b'def preflight():')[0]
    pre=pre.replace(b"cfg['parts']",b"cfg['recovery_parts']")
    state=rec['state']
    info=dict(data_id=e['data'],volume=e['volume'],swap_id=state['7'],table=e['table'],
              anchor=state['anchor'],media=state['media'])
    targets={'/'+k:v[1] for k,v in items.items()}
    code=b'\n'.join([b'import signal,contextlib,time',pre,parser.split(b'def archived(')[0],pkg.read('split_table.py'),
        section(chk,b'def call(',b'def setup('),section(app,b'def table(',b'def compare_tables('),
        section(app,b'def nodes(',b'def publish(').replace(b'(0,2,5,8)',b'(0,5,8)'),
        section(app,b'def filesystem(',b'def clone_root('),
        pkg.read('return_seven.py').split(b'from scripts.partition_plan')[1].split(b'\n',1)[1],
        b'expected,info,parts,targets,session='+repr((e,info,parts,targets,session)).encode(),b"""
check=_require
disk=Path('/sys/class/block/sdd')
diskname='/dev/sdd'
data=Path('/dev/sdd5')
blocks=510740398080//B
os.environ.clear()
os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
os.umask(0o077)
cfg=_maintenance()
# jammy_daily_build clears the legacy home fields on a RAM desktop.
# offline() reads slot 8's actual UUID from its superblock against the sealed enrollment.
check(cfg['parts']==parts and cfg['data']==info['data_id'] and cfg['swap']==info['swap_id']
      and cfg['volume']=='' and cfg['capacity']==0 and cfg['anchor']==info['anchor']
      and [cfg['bytes'],cfg['sha256']]==info['media'],'maintenance binding')
offline()
check(any(int(p.read_text())>=65 for p in Path('/sys/class/power_supply').glob('*/capacity')),'charge battery')
check(call('findmnt','-nro','FSTYPE','-M','/run').strip()==b'tmpfs','RAM workspace')
for path,digest in targets.items():
    check(hashlib.sha256(call('debugfs','-R','cat '+path,'/dev/sdd2')).hexdigest()==digest,'entry mismatch')
boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
check(str(uuid.UUID(boot_id))==boot_id,'invalid session')
mark=Path('/run/kirin-return-started')
check(not os.path.lexists(mark),'interrupted operation')
if session is None:
    consolidate(False)
    offline()
    print('READY',boot_id,flush=True)
else:
    check(boot_id==session,'different session')
    mark.touch(exist_ok=False)
    for sig in (signal.SIGHUP,signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,signal.SIG_IGN)
    with open('/run/kirin-return.log','xb') as log:
        output=os.dup(1)
        os.dup2(log.fileno(),1)
        os.dup2(log.fileno(),2)
        consolidate(True)
        os.sync()
        idle(parts)
        print('COMPLETE',flush=True)
        os.dup2(output,1)
    print('JOINED',hashlib.sha256(table()).hexdigest(),flush=True)
"""])
    compile(code,'return-ram','exec')
    return code


def send(ssh,cwd,apply):
    check(sys.stdin.isatty(),'interactive session')
    rec,e,parts=bridge.enrollment()
    items=json.loads(fi.backup.unseal(store/'return-boot.dpapi'))
    check(list(items)==list(bridge.NAMES),'boot list')
    ready=store/'ready.dpapi'
    started=store/'started.dpapi'
    check(not started.exists(),'operation was started, inspect only')
    session=None
    if apply:
        session=str(uuid.UUID(fi.backup.unseal(ready).decode()))
        check(input('Retire verified 48 GiB Independent and grow Data. Type JOIN: ')=='JOIN','cancelled')
    code=program(rec,e,parts,items,session)
    cmd=('grep -qw kirin_data_check /proc/cmdline && test -b /dev/sdd8 && '+fi.inspect_boot.SUDO+
         '-- /usr/bin/python3 -ISBu -c '+shlex.quote(partition_stage.BOOTSTRAP)+' '+ib.sha(code)+' '+str(len(code)))
    secret=getpass.getpass('Maintenance sudo (hidden): ')
    if apply:
        fi.backup.seal(started,(session+' '+ib.sha(code)).encode())
    proc=subprocess.run([*ssh,cmd],cwd=cwd,input=secret.encode()+b'\n'+code,capture_output=True)
    if proc.returncode or len(proc.stdout.splitlines())!=1:
        print('Stopped. Inspect before further action. Lines:',
              re.findall(rb'File "kirin-stage", line (\d+)',proc.stderr))
        raise SystemExit(1)
    action,value=proc.stdout.strip().split()
    if apply:
        check(action==b'JOINED' and re.fullmatch(b'[0-9a-f]{64}',value),'result')
        fi.backup.seal(store/'joined.dpapi',value)
        print('Seven partitions verified. Data extended and checked offline.')
    else:
        check(action==b'READY' and str(uuid.UUID(value.decode())).encode()==value,'preview')
        fi.backup.seal(ready,value)
        print('Offline read-only preview verified.')
