"""Verify both offline copies and known files before either can become active."""
import argparse
import getpass
import json
import re
import shlex
import sys

from lab.build import check
from scripts import inspect_boot, system_host as host, volume_inspect

VERIFY = r"""
import struct
def verify_pair(cfg,mode):
    require(inspect()=={k:v for k,v in cfg.items() if k not in ('home','system','system_size')},'layout')
    require(FOLDER.resolve()==FOLDER and FOLDER.stat().st_uid==0 and
            stat.S_IMODE(FOLDER.stat().st_mode)==0o700,'folder')
    require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'ac')
    require(Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','data')
    fs=os.statvfs(str(DATA))
    require(not fs.f_flag & os.ST_RDONLY,'data read only')
    if mode=='start':
        require(fs.f_bavail*fs.f_frsize>cfg['system_size']+cfg['size']+32*1024**3,'space')
    for key in ('system','home'):
        image=FOLDER/(key+'.img')
        copy=FOLDER/(key+'.recovered-04')
        backup=FOLDER/(key+'.before-recovery-04')
        def state(p):
            st=p.lstat()
            require(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==0 and st.st_nlink==1 and
                    st.st_dev==DATA.stat().st_dev and stat.S_IMODE(st.st_mode)==0o600 and
                    st.st_size==cfg['size' if key=='home' else 'system_size'] and fsid(p)==cfg[key] and
                    not tool('/sbin/losetup','-j',str(p)),'file')
            with p.open('rb') as f:
                f.seek(1024)
                sb=f.read(1024)
            return (struct.unpack_from('<H',sb,58)[0],bool(struct.unpack_from('<I',sb,96)[0]&4),
                    struct.unpack_from('<I',sb,232)[0],st.st_blocks*512>=st.st_size)
        if mode=='start':
            require(state(image)[1] and not os.path.lexists(copy) and not os.path.lexists(backup),'pending')
            continue
        if mode=='switched':
            require(state(backup)[1] and not os.path.lexists(copy),'original')
            copy=image
        else:
            require(state(image)[1] and not os.path.lexists(backup),'original')
        require(state(copy)==(1,False,0,True),'not clean')
        tool('/sbin/e2fsck','-fn',str(copy))
        def cat(name):
            return tool('/sbin/debugfs','-R','cat '+name,str(copy))
        if key=='home':
            require(cat('/proof.txt')=='5827' and '9162' in cat('/kirin-check.txt').splitlines()
                    and cat('/Documents/Kirin-check-f42e208.txt')=='Kirin Ubuntu GNOME persistence check f42e208','note')
        else:
            require(cat('/etc/kirin/system-id')==cfg[key] and
                    cat('/.noble-desktop-v1/etc/kirin/installed')==cfg[key] and
                    cat('/.workstation-v1/etc/kirin/workstation-v1')=='1','enrollment')
            for root,pkg in (('/.noble-desktop-v1','ubuntu-desktop-minimal'),('/.workstation-v1','gnome-clocks')):
                require(any(r.startswith('Package: '+pkg+'\n') and 'Status: install ok installed' in r.splitlines()
                        for r in cat(root+'/var/lib/dpkg/status').split('\n\n')),'package')
    print('KIRIN-PAIR-OK '+mode)
verify_pair(json.loads(sys.argv[1]),sys.argv[2])
"""


def verify(run,mode):
    check(mode in ('start','copies','switched'),'phase')
    src=host.program().split('def verify(')[0]+VERIFY
    compile(src,'pair','exec')
    cfg=json.loads(host.MANIFEST.read_text())['device']
    cmd=inspect_boot.SUDO+'-- /usr/bin/python3 -I -S -B -c '+shlex.quote(src)+' '+shlex.quote(json.dumps(cfg))+' '+mode
    check(len(cmd)<7800,'length')
    out=run(cmd)
    check(('KIRIN-PAIR-OK '+mode).encode() in out.splitlines(),'pair verification')
    print('Verified pair:',mode,flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('mode',choices=['clone','switch','copies','switched'])
    opts=parser.parse_args()
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',opts.target),'target')
    run=inspect_boot.command_runner(opts.target,getpass.getpass('UOS SSH (hidden): '),timeout=1000)
    if opts.mode=='clone':
        verify(run,'start')
        for key in ('system','home'):
            volume_inspect.recover(run,key,'clone')
        verify(run,'copies')
    elif opts.mode=='switch':
        verify(run,'copies')
        for key in ('system','home'):
            volume_inspect.recover(run,key,'activate')
        verify(run,'switched')
        volume_inspect.inspect(run)
    else:
        verify(run,opts.mode)


if __name__=='__main__':
    main()
