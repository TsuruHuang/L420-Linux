"""Developer-only reversible boot entry. Deliberately separate from the factory wizard."""
import argparse
import getpass
import io
import json
import shlex
import subprocess
import sys
import uuid
from scripts import daily_retire, factory_install as client, independent_backup as ib, trial_host
from trial import test22_build as test
from trial.system_build import replace

check=test.check
ROOT=client.ROOT/'developer-test22'
TICKET=ROOT/'entry.dpapi'


def extend(old):
    _,block,_,_=old.split(b'menuentry ')
    check(block.startswith(b"'Ubuntu 22.04 Independent'") and block.endswith(b'\n}\n')
          and old.count(b' noresume ')==3 and b'kirin_test22' not in old and
          b'kirin-test22' not in old and b'set default' not in old,'unexpected custom menu')
    block=replace(block,b"'Ubuntu 22.04 Independent'",b"'Ubuntu 22.04 Test'")
    block=replace(block,b"'kirin-partition'",b"'kirin-test22'")
    block=replace(block,test.boot.split.FLAGS.encode(),test.FLAGS.encode())
    block=replace(block,b'initrd /kirin-ubuntu-net.gz /kirin-partition-r1.gz',
                  b'initrd /kirin-ubuntu-net.gz /kirin-test22.gz')
    check(b'resume=' not in block and b'kirin-partition' not in block and
          block.count(b' kirin_test22')==1 and len(old+block)<8100,'invalid entry')
    return b'menuentry '+block


def prepare():
    enrolled,table=ib.live_enrollment()
    plan=daily_retire.plan.plan(daily_retire.plan.FULL)
    old=daily_retire.reduced(plan['menu'])
    shared=plan['shared']
    check(enrolled['daily_retired'] and enrolled['profile']=='compact-r1' and
          enrolled['parts']==shared['parts'] and table==plan['table'] and shared['disk']=='sdd'
          and ib.sha(old)==enrolled['boot']['/grub/custom.cfg'],'unknown developer machine')
    cfg={k:shared[k] for k in ('disk','parts','swap','data','anchor')}
    cfg.update(volume=str(uuid.uuid4()),bytes=test.kit.MEDIA[0],sha256=test.kit.MEDIA[1])
    blob=test.boot.split.maintenance.pack(*test.parts(cfg))
    extra=extend(old)
    files={'/boot'+k:h for k,h in enrolled['boot'].items() if k!='/grub/custom.cfg'}
    files.update({k:r['sha256'] for k,r in trial_host.BASELINE.items() if k!='/boot/grub/grubenv'})
    spec=dict(original=old,extra=extra,before=ib.sha(old),after=ib.sha(old+extra),
              files=files,layer=ib.sha(blob),length=len(blob),table=ib.sha(table),
              media=cfg['sha256'],size=cfg['bytes'],anchor=cfg['anchor'])
    return spec,blob


class Stream:
    def __init__(self,blob):
        self.blob=blob

    def open(self,mode):
        check(mode=='rb','read only')
        return io.BytesIO(self.blob)


def remote(target,pw,spec,action,blob=None):
    program=('spec='+repr(spec)+'\naction='+repr(action)+'\n').encode()+test.pkg.read('test22_uos.py')
    compile(program,'test22-uos','exec')
    result=client.stock_command(target,pw,program,(Stream(blob),{}) if blob else None)
    check(result==('TEST22-'+action.upper()+'-OK').encode(),result[:130])
    print(result.decode(),flush=True)


def desktop_command():
    raw=(test.pkg.ROOT/'probes/developer_check.py').read_text(encoding='utf-8')
    plan=json.loads(test.bundle()['test22/plan.json'][1])
    src='VERSIONS='+repr(plan['versions'])+'\nASSETS='+repr(plan['assets'])+'\n'+raw
    compile(src,'read-only post-login check','exec')
    return 'python3 -ISB -c '+shlex.quote(src)


def main():
    import ast
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('action',choices=['inspect','stage','verify','detach','desktop'])
    args.add_argument('target',help='UOS account@private-LAN-IPv4 or confirmed kssh fingerprint for desktop')
    opt=args.parse_args()
    if opt.action=='desktop':
        subprocess.run([sys.executable,'-B','-m','scripts.gnome_client','exec',
                        '--fingerprint',opt.target,'--command',desktop_command()],
                       cwd=test.pkg.ROOT,check=True,timeout=140)
        return
    user,ip=opt.target.split('@')
    check(user.isalnum() and user.isascii() and client.private(ip)==ip,'target')
    pw=getpass.getpass('UOS password (hidden): ')
    if opt.action in ('inspect','stage'):
        spec,blob=prepare()
        remote(opt.target,pw,spec,'inspect')
        print('Test layer bytes',len(blob),flush=True)
        if opt.action=='stage':
            ROOT.mkdir(mode=0o700,exist_ok=False)
            ib.archive.seal(TICKET,repr(spec).encode())
            check(ast.literal_eval(ib.archive.unseal(TICKET).decode())==spec,'encrypted backup')
            remote(opt.target,pw,spec,'stage',blob)
            remote(opt.target,pw,spec,'verify')
    else:
        spec=ast.literal_eval(ib.archive.unseal(TICKET).decode())
        remote(opt.target,pw,spec,opt.action)


if __name__=='__main__':
    main()
