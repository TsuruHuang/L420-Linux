"""Offline APT transactions scoped to the Independent app test."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

EXPECTED={'sqlite3','geany','geany-common','drawing','gnome-clocks','gtk-3-examples'}
DEMO='gtk-3-examples'


def check(ok,reason):
    if not ok:
        raise SystemExit(reason)


def call(*argv):
    p=subprocess.run(argv,stdin=subprocess.DEVNULL,capture_output=True)
    if p.returncode:
        lines=(p.stderr+p.stdout).decode(errors='replace').splitlines()
        errors=[s for s in lines if s.startswith(('E:','dpkg: error','dpkg-deb: error','Error:',' ','Err:'))]
        print('Failure',argv[0],p.returncode,*[s[:140] for s in errors[-4:]],sep='\n',flush=True)
        raise SystemExit(1)
    return p.stdout.decode().strip()


def guard(data_check=None):
    check('kirin_partition' in Path('/proc/cmdline').read_text().split() and
          Path('/etc/kirin/partition-v1').read_bytes()==b'jammy-independent-1\n' and
          call('findmnt','-nro','SOURCE,FSTYPE','-M','/')=='/dev/sdd8 ext4' and
          call('dpkg','--print-architecture')=='arm64' and
          'VERSION_ID="22.04"' in Path('/usr/lib/os-release').read_text().splitlines(),'target')
    check(all((data_check() if n==5 and data_check else
               Path('/sys/class/block/sdd'+str(n)+'/ro').read_text().strip()=='1') for n in range(1,8))
          and not os.access('/usr/sbin/wpa_supplicant',os.X_OK)
          and call('systemctl','show','-p','LoadState','--value','systemd-networkd.service')=='masked'
          and call('systemctl','is-active','kirin-lease.service')=='active','protected services')
    check(not call('dpkg','--audit'),'unfinished dpkg transaction')


def installed():
    lines=call('dpkg-query','-W','-f=${Package}:${Architecture} ${db:Status-Status} ${Version}\n')
    return {x.split()[0]:x.split()[2] for x in lines.splitlines() if x.split()[1]=='installed'}


def validate(plan,removing):
    actions={'Inst':set(),'Remv':set(),'Purg':set(),'Conf':set()}
    for row in plan.splitlines():
        kind,_,tail=row.partition(' ')
        if kind in actions:
            check(not (kind=='Inst' and ' [' in tail.split(' (')[0]),'upgrade')
            actions[kind].add(tail.split()[0].split(':')[0])
    if removing:
        check(actions==dict(Inst=set(),Remv={DEMO},Purg=set(),Conf=set()),'unexpected removal')
    else:
        check(actions==dict(Inst=EXPECTED,Remv=set(),Purg=set(),Conf=EXPECTED),'unexpected install')


def run(meta,mode):
    check(mode in ('plan','install','remove-demo') and set(meta)==EXPECTED,'operation')
    check(os.getuid()==(1000 if mode=='plan' else 0),'account')
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/nonexistent',
                      DEBIAN_FRONTEND='noninteractive',NEEDRESTART_MODE='l')
    os.chdir('/')
    guard()
    before=installed()
    removing=mode=='remove-demo'
    additions={k+':'+v['architecture']:v['version'] for k,v in meta.items()}
    for p,v in additions.items():
        check((before.get(p)==v if removing else p not in before),'unexpected package state '+p)
    with tempfile.TemporaryDirectory(dir='/tmp' if mode=='plan' else '/run',prefix='kirin-apps-') as folder:
        # Jammy --no-download also breaks APT's local file transport. Empty sources
        # and lists instead. Only the SHA-checked absolute paths below are candidates.
        lists=Path(folder)/'lists'
        (lists/'partial').mkdir(parents=True)
        args=['apt-get','--no-install-recommends','-o','Dpkg::Use-Pty=0',
              '-o','Dir::State::lists='+str(lists),'-o','Dir::Cache::pkgcache=','-o','Dir::Cache::srcpkgcache=',
              '-o','Dir::Etc::sourcelist=/dev/null','-o','Dir::Etc::sourceparts=-']
        if removing:
            args.extend(('remove',DEMO))
        else:
            args.extend(('--no-remove','install'))
            for name in sorted(meta):
                spec=meta[name]
                raw=sys.stdin.buffer.read(spec['size'])
                check(hashlib.sha256(raw).hexdigest()==spec['sha256'],'transfer checksum')
                dest=Path(folder)/(name+'.deb')
                with dest.open('xb') as out:
                    out.write(raw)
                dest.chmod(0o644)
                for key,val in [('Package',name),('Version',spec['version']),('Architecture',spec['architecture'])]:
                    check(call('dpkg-deb','-f',str(dest),key)==val,'control record')
                args.append(str(dest))
            os.chmod(folder,0o755)
        check(not sys.stdin.buffer.read(1),'unexpected trailing bytes')
        prospective=call(*args,'--simulate')
        print(*[r[:100] for r in prospective.splitlines() if r.startswith(('Inst ','Remv ','0 upgraded'))],sep='\n',flush=True)
        validate(prospective,removing)
        if mode=='plan':
            return
        check(before==installed(),'state changed')
        call(*args,'-y')
        after=installed()
        wanted=dict(before)
        if removing:
            del wanted[DEMO+':'+meta[DEMO]['architecture']]
        else:
            wanted.update(additions)
        check(wanted==after,'package set mismatch')
        guard()
        call('apt-get','-q','check')
        print('Verified',mode,len(after)-len(before),'packages and clean audit',flush=True)
