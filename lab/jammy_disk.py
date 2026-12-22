"""Install, power off and sign in again on a disposable synthetic L420 disk."""
from pathlib import Path
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import time

from lab import build, jammy_l420, jammy_retry, jammy_shape, noble_check, vm
from lab.build import check
from lab.jammy_apt import script
from scripts.jammy_media import digest
from trial import jammy_disk_build as field
from trial.system_build import replace

CASES = dict(jammy_l420.CASES, identity='filesystem identity', capacity='image shape')


class Guest(jammy_retry.Guest):
    native_exit = False
    FLAGS = field.FLAGS
    pack = staticmethod(field.pack)

    def __init__(self,password):
        self.password = password

    def parts(self,cfg,base):
        entry,files = field.parts(cfg,base)
        boot = files[field.KEY][1]
        boot = replace(boot,b'        password = create_password()',b"""        check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'lab')
        password = Path('/one-use').read_bytes()
        Path('/one-use').unlink()""")
        files[field.KEY]=(0o600,boot)
        if self.password:
            files['one-use']=(0o600,self.password.encode())
        return entry,files

    @staticmethod
    def login_script(src):
        body=src[:src.index(b'test ! -e /home/ubuntu/document')]
        body=replace(body,b' = overlay',b' = ext4')
        body=replace(body,b'test ! -e /run/initramfs/preview-source/root',b"""test -f /etc/kirin/jammy-installed
test ! -e /run/initramfs/one-use
test "$(cat /run/initramfs/preview-source/root/.kirin-ubuntu-v1/system.img)" = old-system
test "$(cat /run/initramfs/preview-source/root/.kirin-ubuntu-v1/home.img)" = old-home
test "$(cat /run/initramfs/preview-source/notes.txt)" = 'protected data fixture'
test "$(stat -c %a /usr/bin/sudo)" = 4755
id -nG ubuntu | grep -qw sudo""")
        body=replace(body,b' = L\n',b' = P\n')
        body=replace(body,b'vda vda1 vda2 vda3 vda4 vda5 vda6 vda7',b'vda1 vda2 vda3 vda4 vda6 vda7')
        body=replace(body,b'echo KIRIN-GUARDS',b"""echo KIRIN-GUARDS
for tick in $(seq 1 200); do
    if pgrep -u gdm -x gnome-shell >/dev/null; then break; fi
    sleep 2
done
pgrep -u gdm -x gnome-shell >/dev/null
echo JAMMY-GREETER""")
        # This radio starts before pivot_root. Its /run remains in the RAM root.
        checks=replace(script('jammy_login.sh'),b'/run/radio-status',b'/run/initramfs/run/radio-status',2)
        return body+checks+b"""
if grep -qw first_boot /proc/cmdline; then
    as_user sh -ec 'test ! -e ~/document; echo persistent > ~/document'
else
    test "$(as_user cat /home/ubuntu/document)" = persistent
    echo JAMMY-DOCUMENT
fi
dpkg --audit
test -z "$(dpkg --audit)"
test "$(wc -l </proc/swaps)" -eq 1
systemctl --failed --no-pager
trap - EXIT
echo JAMMY-EXIT
systemctl poweroff
"""


def run(name,case):
    folder=build.CACHE/name
    check(folder.resolve().parent==build.CACHE.resolve() and not folder.is_symlink()
          and name.startswith('jammy-') and case in CASES,'simulation input')
    cfg=dict(jammy_shape.config(folder,12288), volume=(folder/'volume').read_text(), capacity=8<<30)
    if case=='identity':
        cfg['volume']=cfg['data'][:-1]+('0' if cfg['data'][-1]!='0' else '1')
    if case=='capacity':
        cfg['capacity']+=4096
    seed=folder/'preview.raw'
    vm.fixture(seed,folder,extra_data_mib=12288)
    trial=Path(tempfile.mkdtemp(dir=folder,prefix='install-'+case+'-'))
    print(trial.name,flush=True)
    disk=trial/'target.raw'
    shutil.copyfile(seed,disk)
    vm.fixture(disk,trial,extra_data_mib=12288)
    before=(folder/'sha256').read_text()
    check(digest(disk)==before,'source drift')
    base=field.ram.native.system.home.base()
    proof=field.signature(cfg,base)
    password=''.join(secrets.choice(string.ascii_lowercase) for _ in range(14))
    for second in ([False,True] if case=='normal' else [False]):
        initrd=trial/'lab.cpio'
        initrd.write_bytes(jammy_l420.fixture(cfg,base,case,Guest('' if second else password)))
        cmd=jammy_l420.command(case)
        i=cmd.index('-append')+1
        cmd[i]=cmd[i].replace(field.retry.FLAGS,field.FLAGS)+(' readback' if second else ' first_boot')
        check(cmd[cmd.index('-nic')+1]=='none' and '-netdev' not in cmd and cmd.count('-drive')==1
              and cmd[cmd.index('-drive')+1]=='file=target.raw,if=none,format=raw,id=target','isolation')
        cmd += ['-netdev','user,id=lease,restrict=on,ipv6=off','-device','virtio-net-device,netdev=lease']
        log=trial/'console.log'
        if second:
            log.rename(trial/'first.log')
        log.touch()
        with subprocess.Popen(cmd,cwd=trial,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL) as proc:
            def send(s):
                proc.stdin.write((s+'\n').encode())
                proc.stdin.flush()

            def wait(marker,limit=420):
                for _ in range(limit*2):
                    data=log.read_bytes()
                    if marker.encode() in data:
                        print(marker,flush=True)
                        return
                    if (proc.poll() is not None or b'LAB-FAILED' in data or b'Kernel panic' in data
                            or (case=='normal' and b'KIRIN STOP' in data)):
                        break
                    time.sleep(.5)
                raise RuntimeError(data[-800:].decode(errors='replace'))

            try:
                if case!='normal':
                    wait('Stopped. ENTER to return')
                    check(('KIRIN STOP ValueError '+CASES[case]).encode() in log.read_bytes(),'wrong rejection')
                    send('')
                else:
                    wait('Opening installed' if second else 'Ubuntu 22.04 installed.',900)
                    wait('KIRIN-GUARDS')
                    wait('JAMMY-GREETER')
                    for _ in range(35):
                        path=trial/'screen.ppm'
                        path.unlink(missing_ok=True)
                        send('screendump screen.ppm')
                        time.sleep(5)
                        if path.exists() and noble_check.graphical(path.read_bytes()):
                            break
                    else:
                        raise RuntimeError('no greeter pixels')
                    time.sleep(15)
                    send('sendkey ret')
                    time.sleep(12)
                    for letter in password:
                        send('sendkey '+letter)
                        time.sleep(.35)
                    send('sendkey ret')
                    wait('JAMMY-AUTO-LAN' if second else 'JAMMY-SAVED-LAN')
                    if second:
                        wait('JAMMY-DOCUMENT')
                    wait('JAMMY-EXIT')
                    wait('Storage safely closed')
                check(proc.wait(timeout=100)==0 and b'Kernel panic' not in log.read_bytes(),'shutdown')
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                initrd.unlink(missing_ok=True)
    if case!='normal':
        check(digest(disk)==before,'guard wrote disk')
        disk.unlink()
    check(field.signature(cfg,base)==proof,'version drift')
    print('PASS',case,proof,flush=True)


if __name__=='__main__':
    for case in sys.argv[2:]:
        run(sys.argv[1],case)
