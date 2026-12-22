"""Post-login developer check. Ordinary Ubuntu user. No network names or identifiers."""
import hashlib
import json
import os
import stat
from pathlib import Path
import subprocess as sp


def read(*args):
    return sp.check_output(args,stderr=sp.DEVNULL,stdin=sp.DEVNULL,timeout=8,text=True).strip()


def verify_files(assets, base=Path('/')):
    matched=0
    changed=[]
    unavailable=[]
    for name,(mode,digest) in sorted(assets.items()):
        p=base/name
        if not p.is_relative_to(base) or '..' in p.parts:
            raise ValueError('unexpected asset path')
        try:
            st=p.lstat()
            if (stat.S_ISREG(st.st_mode) and p.resolve()==p and st.st_uid==st.st_gid==0
                    and stat.S_IMODE(st.st_mode)==mode and st.st_size<=16<<20
                    and hashlib.sha256(p.read_bytes()).hexdigest()==digest):
                matched+=1
            else:
                changed.append(name)
        except FileNotFoundError:
            changed.append(name)
        except OSError:
            unavailable.append(name)
    return dict(matched=matched,total=len(assets),changed=changed,unavailable=unavailable)


def inspect(versions,assets):
    flags=Path('/proc/cmdline').read_text().split()
    if not (os.getuid()==1000 and {'kirin_test22','kirin_partition','noresume'}<=set(flags) and
            Path('/').stat().st_dev==Path('/dev/sdd5').stat().st_rdev==Path.home().stat().st_dev and
            read('findmnt','-nro','FSROOT,FSTYPE','-M','/')=='/root/.kirin-test22/rootfs ext4' and
            Path('/etc/kirin/partition-v1').read_text().strip()=='jammy-independent-1'):
        raise ValueError('wrong desktop')
    rows=Path('/proc/self/mountinfo').read_text().splitlines()
    block=read('findmnt','-nro','MAJ:MIN','-M','/')
    return dict(test_root=True,files=verify_files(assets),
                protected=all(Path('/sys/class/block/sdd'+str(i)+'/ro').read_text().strip()=='1'
                              for i in (1,2,3,4,6,7,8)),
                no_data_root=not any(row.split()[2:4]==[block,'/'] for row in rows),
                no_swap=len(Path('/proc/swaps').read_text().splitlines())==1,
                no_setup=not Path('/etc/kirin/first-login').exists(),
                packages={name:read('dpkg-query','-W','-f=${Status} ${Version}','kirin-l420-'+name)
                          =='install ok installed '+version for name,version in sorted(versions.items())},
                services_failed=len(read('systemctl','--no-legend','--failed','--plain').splitlines()),
                gdm=read('systemctl','show','-p','ActiveState','--value','gdm.service')=='active',
                radio=Path('/run/kirin-radio').is_socket(),
                bluetooth=Path('/sys/class/bluetooth/hci0').exists(),
                audio=Path('/proc/asound/cards').is_file() and
                      'no soundcards' not in Path('/proc/asound/cards').read_text().lower(),
                usb_service=read('systemctl','show','-p','ActiveState','--value','udisks2')=='active')


if __name__=='__main__':
    print(json.dumps(inspect(VERSIONS,ASSETS),sort_keys=True))
