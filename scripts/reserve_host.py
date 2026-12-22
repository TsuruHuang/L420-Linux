"""UOS one-time offline reservation check and exit hook. Never reboot."""
import argparse
from functools import lru_cache
import getpass
import json
import re
import shlex
import sys
from scripts import station_host as station, system_host, inspect_boot, trial_host as host
from scripts.collect import digest
from lab.build import check
from trial import reserve_build as fix

ONCE = """
import struct
def maintain(cfg):
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    require(inspect()=={k:v for k,v in cfg.items() if k not in ('home','system','system_size')},'layout')
    require(FOLDER.resolve()==FOLDER and FOLDER.stat().st_uid==0 and
            stat.S_IMODE(FOLDER.stat().st_mode)==0o700 and FOLDER.stat().st_dev==DATA.stat().st_dev,'directory')
    require(cfg['size']==16*1024**3 and not tool('/sbin/losetup','-j',str(IMAGE)), 'home')
    require(Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','data')
    def clean():
        require(fsid(IMAGE)==cfg['home'],'identity')
        with IMAGE.open('rb') as f:
            f.seek(1024)
            sb=f.read(1024)
        require(struct.unpack_from('<H',sb,58)[0]==1 and
                not struct.unpack_from('<I',sb,96)[0]&4 and
                struct.unpack_from('<I',sb,232)[0]==0,'unclean')
    clean()
    def checksum():
        return tool('/usr/bin/sha256sum',str(IMAGE)).split()[0]
    before=checksum()
    require(reserve_home(IMAGE,cfg['size'],clean,32*1024**3,589824),'not reserved')
    require(checksum()==before,'changed bytes')
    print('KIRIN-RESERVED-CONTENT-IDENTICAL')
maintain(json.loads(sys.argv[1]))
"""


def maintenance():
    source=system_host.program().split('def verify(')[0]
    source+=(fix.w.HERE/'home_reserve.py').read_text()+ONCE
    compile(source,'uos','exec')
    cfg=json.loads(system_host.MANIFEST.read_text())['device']
    cmd=inspect_boot.SUDO+'-- /usr/bin/python3 -I -S -B -c '+shlex.quote(source)+' '+shlex.quote(json.dumps(cfg))
    check(len(cmd)<7800,'length')
    return cmd


def program(source):
    def sub(a,b):
        nonlocal source
        check(source.count(a)==1,'station hook')
        source=source.replace(a,b)
    check(source.count('kirin-station.gz')==2, 'station filename')
    source=source.replace('kirin-station.gz','kirin-reserve.gz')
    sub('100000000<image[\'size\']<250000000',"1000<image['size']<16000")
    sub('data.startswith(MENU.read_bytes())','len(data)>before["size"]')
    sub('old=MENU.read_bytes()[:before[\'size\']]',
        "old=MENU.read_bytes().replace(b' /kirin-reserve.gz',b'').replace(b'/reserve-init',b'/station-init')")
    check(len(shlex.quote(source))<7600,'remote command length')
    return source


@lru_cache(maxsize=1)
def prepare(folder):
    base,_,old=station.prepare(folder)
    net=fix.w.system.home.base()
    sim=fix.overlay(fix.w.addon(station.station_check.spec(),net,{}))
    check(digest(sim)==(fix.w.stage.CACHE/'reserve-tested.txt').read_text(),'test required')
    check(base['menu']['sha256']=='f97c9f5bf84c4ec338f4e6e2dbdc5df20bebc787eb5b9857d0280b0632972db9' and
          base['image']['sha256']=='f1edab29a91536df59653c2252f6a8f41892d7fb7b180fb6a48520fbedc2bc83','station')
    data=fix.w.system.replace(old,b'/kirin-station.gz',b'/kirin-station.gz /kirin-reserve.gz')
    data=fix.w.system.replace(data,b'/station-init',b'/reserve-init')
    cfg=json.loads(system_host.MANIFEST.read_text())['device']
    extra=fix.overlay(fix.w.addon(cfg,net,{}))
    keep=dict(base['keep'])
    keep['kirin-station.gz']=base['image']['sha256']
    return dict(stock=base['stock'],keep=keep,before=base['menu'],image=station.describe(extra),
                menu=station.describe(data)),extra,data


def main():
    from scripts import reserve_host as canonical
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('action',choices=['restore-space','install','verify','remove'])
    opts=parser.parse_args()
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',opts.target),'target')
    folder,=[d.parent for d in host.LOGS.glob('*-stock/boot.dpapi')]
    station.prepare(folder)
    canonical.prepare(folder)
    maintenance()
    host.remote_program('reserve')
    secret=getpass.getpass('UOS SSH (hidden): ')
    run=inspect_boot.command_runner(opts.target,secret)
    if opts.action in ('restore-space','install'):
        host.operate(opts.target,secret,'verify',folder,'station')
        if opts.action=='restore-space':
            response=run(maintenance())
            check(response.splitlines().count(b'KIRIN-RESERVED-CONTENT-IDENTICAL')==1,'content check')
            print('Home reservation restored. Full SHA-256 matched.',flush=True)
        from scripts.volume_inspect import inspect
        inspect(run)
    mode='install' if opts.action=='restore-space' else opts.action
    host.operate(opts.target,secret,mode,folder,'reserve')
    if mode!='verify':
        host.operate(opts.target,secret,'verify',folder,'station' if mode=='remove' else 'reserve')


if __name__=='__main__':
    main()
