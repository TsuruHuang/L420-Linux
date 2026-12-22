"""Conditional journal replay solely on a fresh Jammy copy, retaining its original."""
import json
import shlex
from lab.build import check
from scripts import jammy_disk_inspect as status, system_host, inspect_boot, collect
from trial.system_build import replace

CACHE=status.deploy.CACHE
CLEAN=dict(state=1,pending=0,orphan=0,allocated=1,fsck=0,installed=1,marker=1,jammy=1)


def body():
    core=(system_host.system.HERE/'recover_copy.py').read_text().split("if __name__")[0]
    core=replace(core,"which in ('home','system')","which=='system'")
    core=replace(core,"which+'.","'desktop.",3)
    core=replace(core,"-04'","-01'",2)
    core=replace(core,"    old=validate(src)", """    require(not os.path.lexists(str(FOLDER/'desktop.before-recovery-01')),'existing backup')
    old=validate(src)""")
    core=replace(core,"    if mode=='activate':","""    check_desktop(dst,cfg['system'])
    if mode=='activate':""")
    return core


def program():
    prefix=system_host.program().split('def verify(')[0]
    prefix=prefix[:prefix.index('FOLDER=')]+"FOLDER=ANCHOR/'.kirin-jammy-v1'\n"+prefix[prefix.index('SIZE='):]
    src=prefix+body()+"""
def check_desktop(p,identity):
    def get(cmd):
        return tool('/sbin/debugfs','-R',cmd,str(p))
    require(get('cat /etc/kirin/jammy-installed')==identity,'desktop')
    require('VERSION_ID="22.04"' in get('cat /usr/lib/os-release').splitlines(),'jammy')
    require('Type: regular' in get('stat /home/ubuntu/jammy-check'),'marker')
    with p.open('rb') as f:
        f.seek(1024)
        sb=f.read(1024)
    require(struct.unpack_from('<H',sb,58)[0]==1 and struct.unpack_from('<I',sb,232)[0]==0,'state')

cfg=json.loads(sys.argv[1])
require(cfg['system_size']==32*1024**3 and FOLDER.stat().st_dev==DATA.stat().st_dev,'enrollment')
recover(cfg,'system',sys.argv[2])
"""
    check('.kirin-ubuntu-v1' not in src and 'system.img' not in src and
          'home.img' not in src and len(shlex.quote(src))<7600,'scope')
    compile(src,'copy','exec')
    return src


def main():
    cfg=dict(status.layout(),system=status.deploy.blank()[0]['volume'],system_size=32<<30)
    src=program()
    target,secret=status.deploy.audit.login()
    folder,=[p.parent for p in status.deploy.host.LOGS.glob('*-stock/boot.dpapi')]
    run=inspect_boot.command_runner(target,secret,timeout=1200)
    status.deploy.host.verify_return(run,folder)
    state=status.inspect(run)
    # Source may have holes after an interrupted session. The copy routine
    # verifies each written extent and requires full allocation on the clone.
    check(state==dict(CLEAN,pending=1,allocated=state['allocated']),
          'unexpected journal or desktop state')
    for mode in ('clone','activate'):
        print(mode,flush=True)
        (CACHE/'step.json').write_text(json.dumps(dict(utc=collect.timestamp(),step=mode)))
        data=run(inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(src)+' '+
                 shlex.quote(json.dumps(cfg))+' '+mode)
        check(('KIRIN-RECOVERY-OK system '+mode).encode() in data.splitlines(),'incomplete')
    check(status.inspect(run)==CLEAN,'final readback')
    print('Copy verified, original retained.')


if __name__=='__main__':
    try:
        main()
        result='verified'
    except (Exception,SystemExit) as exc:
        result=type(exc).__name__
    (CACHE/'copy.json').write_text(json.dumps(dict(utc=collect.timestamp(),result=result)))
