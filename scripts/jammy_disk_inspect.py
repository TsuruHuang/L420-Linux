"""Read-only post-install inspection from UOS. Only reports small status fields."""
import json
import re
import shlex
import sys
from scripts import jammy_disk_host as deploy, system_host, inspect_boot, collect
from lab.build import check

PROBE=r'''
import struct
def main(cfg):
    require(inspect()==cfg['layout'],'layout')
    require(Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','outer errors')
    folder=ANCHOR/'.kirin-jammy-v1'
    s=folder.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==0 and s.st_dev==DATA.stat().st_dev
            and stat.S_IMODE(s.st_mode)==0o700,'directory')
    path=folder/'desktop.img'
    st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==st.st_gid==0
            and stat.S_IMODE(st.st_mode)==0o600 and st.st_size==32*1024**3
            and st.st_dev==DATA.stat().st_dev and fsid(path)==cfg['volume'],'file')
    require(not tool('/sbin/losetup','-j',str(path)),'busy')
    with path.open('rb') as f:
        f.seek(1024)
        sb=f.read(1024)
    def read(command):
        return tool('/sbin/debugfs','-R',command,str(path))
    result=subprocess.run(['/sbin/e2fsck','-fn',str(path)],stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=240)
    print('KIRIN-CHECK',struct.unpack_from('<H',sb,58)[0],int(bool(struct.unpack_from('<I',sb,96)[0]&4)),
          struct.unpack_from('<I',sb,232)[0],int(st.st_blocks*512>=st.st_size),result.returncode,
          int(read('cat /etc/kirin/jammy-installed')==cfg['volume']),
          int('Type: regular' in read('stat /home/ubuntu/jammy-check')),
          int('VERSION_ID="22.04"' in read('cat /usr/lib/os-release').splitlines()))
main(json.loads(sys.argv[1]))
'''


def layout():
    device=json.loads(system_host.MANIFEST.read_text())['device']
    return {k:device[k] for k in ('disk','parts','anchor','data','swap','size')}


def inspect(run):
    cfg=dict(layout=layout(),volume=deploy.blank()[0]['volume'])
    src=system_host.program().split('def verify(')[0]+PROBE
    compile(src,'check','exec')
    raw=run(inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(src)+' '+shlex.quote(json.dumps(cfg)))
    row,=re.findall(rb'^KIRIN-CHECK ((?:[0-9]+ ){7}[0-9]+)$',raw,re.M)
    return dict(zip(('state','pending','orphan','allocated','fsck','installed','marker','jammy'),
                    map(int,row.split()),strict=True))


def main():
    target,secret=deploy.audit.login()
    folder,=[p.parent for p in deploy.host.LOGS.glob('*-stock/boot.dpapi')]
    run=inspect_boot.command_runner(target,secret,timeout=360)
    deploy.host.verify_return(run,folder)
    state=inspect(run)
    print(state)
    return state


if __name__=='__main__':
    try:
        result=main()
    except (Exception,SystemExit) as exc:
        result={'failed':type(exc).__name__}
    result['utc']=collect.timestamp()
    (deploy.CACHE/'observed.json').write_text(json.dumps(result))
