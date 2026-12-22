"""Default read-only inspection. Separate explicit modes work only on recovery copies."""
import argparse
import getpass
import json
import re
import shlex
import sys
from scripts import system_host as host, inspect_boot

PROBE=r"""
import errno,struct
def main(cfg):
    require(inspect()=={k:v for k,v in cfg.items() if k not in ('home','system','system_size')},'layout')
    require(FOLDER.resolve()==FOLDER and FOLDER.stat().st_uid==0 and
            stat.S_IMODE(FOLDER.stat().st_mode)==0o700,'directory')
    errors=Path('/sys/fs/ext4/sdd5/errors_count')
    print('KIRIN-DATA',int(bool(os.statvfs(str(DATA)).f_flag & os.ST_RDONLY)),
          int(errors.read_text()) if errors.is_file() else -1,
          int(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online'))))
    for which in ('home','system'):
        p=FOLDER/(which+'.img')
        require(not tool('/sbin/losetup','-j',str(p)),'image active')
        st=p.lstat()
        print('KIRIN-BYTES',which,st.st_size,st.st_blocks*512)
        require(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==0 and st.st_nlink==1 and
                st.st_dev==DATA.stat().st_dev and stat.S_IMODE(st.st_mode)==0o600 and
                st.st_size==cfg['size' if which=='home' else 'system_size'],'image')
        with p.open('rb') as f:
            f.seek(1024)
            sb=f.read(1024)
            end=total=0
            while end<st.st_size:
                try:
                    start=os.lseek(f.fileno(),end,os.SEEK_DATA)
                except OSError as e:
                    if e.errno==errno.ENXIO:
                        break
                    raise
                end=os.lseek(f.fileno(),start,os.SEEK_HOLE)
                require(start<end<=st.st_size,'extent')
                total+=end-start
        require(sb[56:58]==b'\x53\xef' and str(uuid.UUID(bytes=sb[104:120]))==cfg[which],'identity')
        result=subprocess.run(['/sbin/e2fsck','-fn',str(p)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              stdin=subprocess.DEVNULL,timeout=120)
        print('KIRIN-STATUS',which,struct.unpack_from('<H',sb,58)[0],
              int(bool(struct.unpack_from('<I',sb,96)[0]&4)),struct.unpack_from('<I',sb,232)[0],
              int(st.st_blocks*512>=st.st_size),result.returncode)
        if result.returncode==0 and not struct.unpack_from('<I',sb,96)[0]&4:
            def read(path):
                return tool('/sbin/debugfs','-R','cat '+path,str(p))
            if which=='system':
                ready=read('/.workstation-v1/etc/kirin/workstation-v1')=='1'
                if ready:
                    rows=read('/.workstation-v1/var/lib/dpkg/status').split('\n\n')
                    for pkg in ('gnome-clocks','eog','librsvg2-common'):
                        print('KIRIN-STATION',pkg,int(any(r.startswith('Package: '+pkg+'\n') and
                              'Status: install ok installed' in r.splitlines() for r in rows)))
                label=read('/etc/kirin/linked-v1')
                if label in ('offline','lan','online'):
                    print('KIRIN-LINKED',label)
                ok=read('/etc/kirin/system-id')==cfg['system'] and bool(read('/etc/kirin/initialized'))
                ok=ok and any(s.startswith('Package: less\n') and 'Status: install ok installed' in s.splitlines()
                              for s in read('/var/lib/dpkg/status').split('\n\n'))
            else:
                print('KIRIN-STATION','note',int(read('/Documents/Kirin-check-f42e208.txt')==
                      'Kirin Ubuntu GNOME persistence check f42e208'))
                ok=read('/proof.txt')=='5827'
                print('KIRIN-FIELD',int('9162' in read('/kirin-check.txt').splitlines()))
            print('KIRIN-READ',which,total,int(ok))
main(json.loads(sys.argv[1]))
"""


def inspect(run):
    src=host.program().split('def verify(')[0]+PROBE
    cfg=json.loads(host.MANIFEST.read_text())['device']
    raw=run(inspect_boot.SUDO+'-- /usr/bin/python3 -I -S -B -c '+shlex.quote(src)+' '+shlex.quote(json.dumps(cfg)))
    rows=re.findall(rb'^KIRIN-STATUS (home|system) (\d+) (\d+) (\d+) (\d+) (\d+)$',raw,re.M)
    host.check(len(rows)==2,'volume inspection incomplete')
    data=re.search(rb'^KIRIN-DATA ([01] -?\d+ [01])$',raw,re.M)
    host.check(data,'data check incomplete')
    print('data readonly errors ac',data[1].decode())
    for row in re.findall(rb'^KIRIN-BYTES (home|system) ([0-9]+) ([0-9]+)$',raw,re.M):
        print('size and allocated bytes',b' '.join(row).decode())
    for row in re.findall(rb'^KIRIN-STATION (gnome-clocks|eog|librsvg2-common|note) ([01])$',raw,re.M):
        print('workstation marker',b' '.join(row).decode())
    print('volume state needs_recovery orphan allocated readonly_fsck')
    for label in re.findall(rb'^KIRIN-LINKED (offline|lan|online)$',raw,re.M):
        print('last recorded linked session',label.decode())
    for row in rows:
        print(b' '.join(row).decode())
    for row in re.findall(rb'^KIRIN-READ (home|system) ([0-9]+) ([01])$',raw,re.M):
        print('extent bytes and proof',b' '.join(row).decode())
    for result in re.findall(rb'^KIRIN-FIELD ([01])$',raw,re.M):
        print('home field marker',result.decode())


def recover(run,volume,action):
    host.check(volume in ('home','system') and action in ('clone','activate'),'recovery mode')
    src=host.program().split('def verify(')[0]+(host.system.HERE/'recover_copy.py').read_text(encoding='utf8')
    cfg=json.loads(host.MANIFEST.read_text())['device']
    host.check(cfg['system_size']==32*1024**3 and cfg['size']==16*1024**3,'sizes')
    command=inspect_boot.SUDO+'-- /usr/bin/python3 -I -S -B -c '+shlex.quote(src)+' '+shlex.quote(json.dumps(cfg))+' '+volume+' '+action
    host.check(len(command)<7800,'length')
    raw=run(command)
    for line in raw.splitlines():
        if re.fullmatch(rb'KIRIN-RECOVERY-(?:OK [a-z ]+|ERROR [A-Za-z]+ [-0-9 ]+)',line):
            print(line.decode())
    host.check(b'KIRIN-RECOVERY-OK' in raw,'recovery incomplete')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('--password',required=True,action='store_true')
    parser.add_argument('--volume',choices=('home','system'))
    parser.add_argument('--action',choices=('clone','activate'))
    args=parser.parse_args()
    host.check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',args.target),'user@host')
    host.check(bool(args.action)==bool(args.volume),'both volume and action required')
    run=inspect_boot.command_runner(args.target,getpass.getpass('SSH password: '))
    if args.action:
        recover(run,args.volume,args.action)
    else:
        inspect(run)
