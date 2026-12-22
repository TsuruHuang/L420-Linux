"""Short shutdown test on an isolated copy of the already installed lab machine."""
from lab import jammy_l420, jammy_shape, vm, build
from lab.build import check
from trial import jammy_close_build as field
from trial.system_build import replace
import shutil
import subprocess
import tempfile
from pathlib import Path


class Guest:
    pack=staticmethod(field.pack)

    def parts(self,cfg,base):
        entry,files=field.parts(cfg,base)
        boot=files[field.KEY][1]
        boot=replace(boot,b"    verify_file()\n    if not writable:",b"""    if not writable:
        # Lab disk only. Rename in the disposable fixture before regular checks.
        check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes() and cfg['disk']=='vda','lab')
        cmd('umount',str(holder))
        cmd('mount','-t','ext4','-o','rw,'+common,str(data),str(holder))
        if not image.exists():
            image.with_name('desktop.img').rename(image)
        cmd('umount',str(holder))
        cmd('mount','-t','ext4','-o','ro,noload,'+common,str(data),str(holder))
    verify_file()
    if not writable:""")
        boot=replace(boot,b'                enter()',b"""                cmd('mount','--bind','/payload/usr/local/sbin/lab-check',str(root/'usr/local/sbin/lab-check'))
                enter()""")
        files[field.KEY]=(0o600,boot)
        return entry,files

    @staticmethod
    def login_script(_):
        return b"""#!/bin/sh
set -eu
grep -qw jammy_l420_lab /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(cat /home/ubuntu/document)" = persistent
test "$(findmnt -nro FSTYPE -M /)" = ext4
test ! -e /run/initramfs/shutdown
test -S /run/kirin-radio
test "$(cat /run/initramfs/preview-source/notes.txt)" = 'protected data fixture'
for tick in $(seq 1 100); do
    if pgrep -u gdm -x gnome-shell >/dev/null; then break; fi
    sleep 2
done
pgrep -u gdm -x gnome-shell >/dev/null
echo JAMMY-GREETER
if grep -qw check_restart /proc/cmdline; then
    echo preserved >/root/close-test
    systemctl reboot
else
    test "$(cat /root/close-test)" = preserved
    systemctl poweroff
fi
"""


def run():
    folder=build.CACHE/'jammy-z9pqwd6u'
    seed=folder/'install-normal-bjl3jckl'/'target.raw'
    vm.fixture(seed,seed.parent,extra_data_mib=12288)
    trial=Path(tempfile.mkdtemp(dir=folder,prefix='close-'))
    print(trial.name,flush=True)
    disk=trial/'target.raw'
    shutil.copyfile(seed,disk)
    vm.fixture(disk,trial,extra_data_mib=12288)
    cfg=dict(jammy_shape.config(folder,12288),volume=(folder/'volume').read_text(),capacity=8<<30)
    base=field.old.ram.native.system.home.base()
    proof=field.signature(cfg,base)
    (trial/'lab.cpio').write_bytes(jammy_l420.fixture(cfg,base,'normal',Guest()))
    for action in ('reboot','poweroff'):
        cmd=jammy_l420.command()
        i=cmd.index('-append')+1
        cmd[i]=cmd[i].replace(field.old.retry.FLAGS,field.FLAGS)+(' check_restart' if action=='reboot' else '')
        check('-no-reboot' in cmd and cmd[cmd.index('-nic')+1]=='none' and '-netdev' not in cmd
              and cmd.count('-drive')==1 and cmd[cmd.index('-drive')+1]=='file=target.raw,if=none,format=raw,id=target','isolation')
        rc=subprocess.run(cmd,cwd=trial,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,timeout=380)
        log=trial/'console.log'
        data=log.read_bytes()
        log.rename(trial/(action+'.log'))
        check(rc.returncode==0 and b'Kernel panic' not in data and b'KIRIN STOP' not in data and
              b'JAMMY-GREETER' in data and b'Storage safely closed.' in data and
              b'KIRIN 5 - '+action.encode() in data,'exit')
        print('Verified',action,flush=True)
    check(field.signature(cfg,base)==proof,'drift')
    print('PASS',proof,flush=True)


if __name__=='__main__':
    run()
