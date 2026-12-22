"""Fast check of setup and graphical dependencies on a private RAM overlay."""
import re
import secrets
import shutil
import string
import subprocess as sp
import sys

from lab import build, l420_seed, noble_check, vm
from lab.build import check
from lab.l420_check import guard
from scripts.boot_archive import members
from trial import l420_build as native


def run_preflight(name,trial):
    check(re.fullmatch(r'l420-[a-z0-9_]+',name) and re.fullmatch(r'pre[0-9]+',trial),'guest paths')
    folder=build.CACHE/name
    check(folder.resolve().parent==build.CACHE.resolve() and not folder.is_symlink(),'workspace')
    cfg=l420_seed.spec(folder)
    seed=folder/'seed.raw'
    disk=folder/(trial+'.raw')
    vm.fixture(seed,folder,extra_data_mib=l420_seed.EXTRA)
    before=guard(seed,cfg)
    check(not disk.exists() and not disk.is_symlink(),'new fixture only')
    shutil.copyfile(seed,disk)
    vm.fixture(disk,folder,extra_data_mib=l420_seed.EXTRA)
    password=''.join(secrets.choice(string.ascii_lowercase) for _ in range(14))
    base=native.system.home.base()
    entry,files = native.core(cfg,base)
    native.support(files)
    modules=members(noble_check.fixture(password))[1]
    drivers={'overlay.ko':modules['overlay.ko'][1]}
    entry=entry.replace(b'    trap - EXIT',b"""grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(/bin/busybox ls /sys/class/net)" = lo
/bin/busybox insmod /overlay.ko
    trap - EXIT""")
    key='usr/local/sbin/kirin-system'
    boot=files[key][1].replace(b'password = create_password()',b'password = '+repr(password.encode()).encode())
    start=boot.index(b"        cmd('mount','-t','overlay'")
    end=boot.index(b"    for name in ('dev','proc'",start)
    boot=boot[:start]+b"""        partial.mkdir()
        Path('/upper').mkdir()
        Path('/work').mkdir()
        cmd('mount','-t','overlay','-o','lowerdir=/locale:/lower,upperdir=/upper,workdir=/work','overlay',str(partial))
    except Exception:
        raise
"""+boot[end:]
    boot=boot.replace(b"    (partial/'etc/kirin/installed').write_text",b"""    raise ValueError('preflight complete')
    (partial/'etc/kirin/installed').write_text""")
    boot=boot.replace(b'    unmount(container)',b"""    for path in (partial,Path('/locale'),Path('/lower')):
        unmount(path)
    unmount(container)""")
    files[key]=(0o600,boot)
    files['radio.py']=(0o600,b'def radio(): pass')
    files['setup.py']=(0o600,files['setup.py'][1]+b"""
inside('/bin/sh','-ec','''
id ubuntu
ls -ld /etc/kirin /etc/kirin/authorized_keys /usr/bin/ip /usr/share/xsessions /usr/bin/ssh-keygen
ls /usr/share/xsessions
ldd /usr/local/lib/kirin/sshd | grep 'not found' || true
mkdir -p /run/gnome-sshd /run/sshd
ssh-keygen -t ed25519 -q -N '' -f /run/gnome-sshd/host
/usr/local/lib/kirin/sshd -t -f /etc/kirin/debug.conf
python3 -IB -c 'import runpy; runpy.run_path("/usr/local/bin/wifi")'
echo PREFLIGHT-DEPENDENCIES
''')
""")
    (folder/(trial+'.cpio')).write_bytes(base+native.pack(entry,files,drivers))
    cmd=noble_check.command(False,True,True)
    cmd[cmd.index('lab.cpio')]=trial+'.cpio'
    cmd[cmd.index('file:console.log')]='file:'+trial+'.log'
    cmd[cmd.index('-drive')+1]=cmd[cmd.index('-drive')+1].replace('target.raw',disk.name)
    cmd[cmd.index('-append')+1]='console=ttyAMA0 loglevel=4 '+native.FLAGS
    log=folder/(trial+'.log')
    outcome=sp.run(cmd,cwd=folder,stdin=sp.DEVNULL,stdout=sp.DEVNULL,timeout=220)
    check(guard(disk,cfg)==before,'protected sectors')
    check(outcome.returncode==0 and b'PREFLIGHT-DEPENDENCIES' in log.read_bytes() and
          b'Storage safely closed' in log.read_bytes(),'preflight failed')
    print('Preflight OK')


if __name__=='__main__':
    run_preflight(*sys.argv[1:])
