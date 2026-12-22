"""Run the native boot loop against synthetic L420 volumes on a networkless QEMU guest."""
from hashlib import sha256
from pathlib import Path
import re
import secrets
import shutil
import string
import subprocess as sp
import sys
import time

from lab import build, l420_seed, noble_check, remote, vm
from scripts.boot_archive import members
from trial import l420_build as native

check = build.check


def guard(disk,cfg):
    with disk.open('rb') as f:
        data = f.read(vm.DATA_START)
        f.seek(cfg['parts'][5][0]*512)
        return sha256(data+f.read()).digest()


def fixture(cfg,base,password,mode):
    entry,files = native.core(cfg,base)
    modules = members(noble_check.fixture(password))[1]
    drivers = {n:modules[n][1] for n in ('autofs4.ko','overlay.ko','virtio_dma_buf.ko',
                                        'virtio-gpu.ko','virtio_input.ko','binfmt_misc.ko')}
    lab = b'grep -q linux,dummy-virt /proc/device-tree/compatible\ntest "$(/bin/busybox ls /sys/class/net)" = lo\n'
    lab += b''.join(b'/bin/busybox insmod /'+n.encode()+b'\n' for n in drivers)
    entry = entry.replace(b'    trap - EXIT',lab+b'    trap - EXIT')
    key = 'usr/local/sbin/kirin-system'
    boot = files[key][1]
    boot = boot.replace(b'password = create_password()',b'password = '+repr(password.encode()).encode())
    if mode=='copy':
        boot = boot.replace(b"    for name in ('dev','proc'", b"    raise ValueError('copy done')\n    for name in ('dev','proc'")
        files['radio.py']=(0o600,b'def radio(): pass')
    else:
        native.support(files)
        if mode=='preview':
            # Fast path using volatile copy-on-write mounts. Never accepted as a field proof.
            start=boot.index(b"        cmd('mount','-t','overlay'")
            end=boot.index(b"    for name in ('dev','proc'",start)
            boot=boot[:start]+b"""        partial.mkdir()
        Path('/upper').mkdir()
        Path('/work').mkdir()
        cmd('mount','-t','overlay','-o','lowerdir=/locale:/lower,upperdir=/upper,workdir=/work','overlay',str(partial))
    except Exception:
        raise
"""+boot[end:]
            boot=boot.replace(b'    partial.rename(target)',b'    os.sync()')
            boot=boot.replace(b"target = container/'.noble-desktop-v1'",b"target = Path('/preview')")
            boot=boot.replace(b"    (partial/'etc/kirin/installed')",b"""    target.mkdir()
    cmd('mount','--move',str(partial),str(target))
    partial.rmdir()
    (target/'etc/kirin/installed')""")
            boot=boot.replace(b"    cmd('umount',str(container))",b"    cmd('umount',str(target))\n    cmd('umount',str(container))")
            boot=boot.replace(b"state.read_text().split()[0]+'[/.noble-desktop-v1]'",b"'overlay'")
            boot=boot.replace(b'    unmount(container)',b"""    for path in (partial,target,Path('/locale'),Path('/lower')):
        unmount(path)
    unmount(container)""")
            files['shutdown']=(0o755,b'#!/usr/bin/python3 -ISBu\n'+boot)
            f='payload/usr/local/lib/kirin/debug.py'
            files[f]=(0o644,files[f][1].replace(b"b'ext4'",b"b'overlay'"))
        if mode.startswith('cached'):
            start=boot.index(b'    fs = os.statvfs(container)')
            end=boot.index(b"    for name in ('dev','proc'",start)
            boot=(boot[:start]+boot[end:]).replace(b'not os.path.lexists(partial)',b'partial.is_dir()')
        setup = files['setup.py'][1]+b'\n'+(build.LAB/'l420_service.py').read_bytes()
        files['setup.py']=(0o600,setup)
        # No real radio, SSH login or routes in the guest.
        files['radio.py']=(0o600,b"""def radio():
    import os,socket,signal
    s=socket.socket(socket.AF_UNIX)
    s.bind('/run/kirin-radio')
    os.chown('/run/kirin-radio',0,1000)
    os.chmod('/run/kirin-radio',0o660)
    s.listen(1)
    client,_=s.accept()
    if client.makefile('rb').readline(150)==b'6c6162 '+b'a'*64+b'\\n':
        open('/dev/mock-reconnected','xb').close()
        client.sendall(b'Wi-Fi connected.\\n')
    client.close()
    signal.pause()
""")
        script=(build.LAB/'noble_check.sh').read_bytes().replace(b'\r\n',b'\n')
        for a,b in [(b'noble_desktop_lab',b'kirin_noble'),(b'noble_storage_lab',b'kirin_noble'),
                    (b'/dev/loop0[/.desktop]',b'/dev/loop1[/.noble-desktop-v1]'),
                    (b'-M /home)" = /dev/loop1',b'-M /home/ubuntu)" = /dev/loop0'),
                    (b'labuser',b'ubuntu'),(b'echo NOBLE-SYSTEMD',
                    (build.LAB/'l420_extra.sh').read_bytes()+b'\necho NOBLE-SYSTEMD')]:
            script=script.replace(a,b)
        if mode=='preview':
            script=script.replace(b'/dev/loop1[/.noble-desktop-v1]',b'overlay')
            script=script.replace(b'test "$(cat /etc/noble-proof)" = installed',b'test -x /sbin/init')
        script=script.replace(b'echo NOBLE-USER',b'as_user timeout 140 python3 -IB /usr/local/lib/keyring-lab.py\necho NOBLE-USER')
        script=script.replace(b'sleep 48',b'''sleep 55
loginctl list-sessions
as_user systemctl --user is-active graphical-session.target || :
pgrep -a -u 1000 -x gnome-shell || :
cat /sys/class/tty/tty0/active
sleep 55''')
        files['payload/usr/local/lib/keyring-lab.py']=(0o644,(build.LAB/'l420_keyring.py').read_bytes())
        files['payload/usr/local/sbin/noble-check']=(0o755,script)
    files[key]=(0o600,boot)
    return base+native.pack(entry,files,drivers)


def run(name,trial,mode):
    check(re.fullmatch(r'l420-[a-z0-9_]+',name) and re.fullmatch(r'test[0-9]+',trial),'guest paths')
    folder=build.CACHE/name
    check(folder.resolve().parent==build.CACHE.resolve() and not folder.is_symlink(),'workspace')
    cfg=l420_seed.spec(folder)
    check(re.fullmatch(r'copy|full|preview|cached[0-9]+',mode),'trial mode')
    seed=folder/('test'+mode[6:]+'.raw' if mode.startswith('cached') else 'seed.raw')
    if mode.startswith('cached'):
        check(b'copy done' in seed.with_suffix('.log').read_bytes() and
              b'Storage safely closed' in seed.with_suffix('.log').read_bytes(),'checkpoint')
    disk=folder/(trial+'.raw')
    vm.fixture(seed,folder,extra_data_mib=l420_seed.EXTRA)
    before=guard(seed,cfg)
    check(not disk.exists() and not disk.is_symlink(),'new fixture only')
    shutil.copyfile(seed,disk)
    vm.fixture(disk,folder,extra_data_mib=l420_seed.EXTRA)
    password=''.join(secrets.choice(string.ascii_lowercase) for _ in range(14))
    base=native.system.home.base()
    proof=native.signature(base)
    (folder/(trial+'.cpio')).write_bytes(fixture(cfg,base,password,mode))
    cmd=noble_check.command(False,True,True)
    cmd[cmd.index('lab.cpio')]=trial+'.cpio'
    cmd[cmd.index('file:console.log')]='file:'+trial+'.log'
    cmd[cmd.index('-drive')+1]=cmd[cmd.index('-drive')+1].replace('target.raw',disk.name)
    cmd[cmd.index('-append')+1]='console=ttyAMA0 loglevel=4 systemd.mask=serial-getty@ttyAMA0.service '+native.FLAGS
    log=folder/(trial+'.log')
    if mode!='copy':
        for step in ('first_boot','readback'):
            cmd[cmd.index('file:'+trial+'.log')]='file:'+trial+'-'+step+'.log'
            boot(cmd.copy(),folder,trial+'-'+step,password,step)
            cmd[cmd.index('file:'+trial+'-'+step+'.log')]='file:'+trial+'.log'
            check(guard(disk,cfg)==before,'protected sectors')
        if mode=='full':
            check(native.signature(base)==proof,'test source changed during run')
            (build.CACHE/'l420-tested.txt').write_text(proof)
        print('Desktop and protected sectors OK')
        return
    with sp.Popen(cmd,cwd=folder,stdin=sp.PIPE,stdout=sp.DEVNULL) as proc:
        try:
            proc.wait(timeout=3000)
        finally:
            if proc.poll() is None:
                proc.kill()
    check(proc.returncode==0 and b'copy done' in log.read_bytes() and b'Storage safely closed' in log.read_bytes(),'copy')
    check(guard(disk,cfg)==before,'protected sectors')
    print('L420 copy and disk checks OK')


def boot(cmd,folder,prefix,password,step):
    log=folder/(prefix+'.log')
    log.touch()
    cmd[cmd.index('-append')+1]+=' '+step
    with sp.Popen(cmd,cwd=folder,stdin=sp.PIPE,stdout=sp.DEVNULL) as proc:
        def send(line):
            proc.stdin.write((line+'\n').encode())
            proc.stdin.flush()

        def wait(marker,seconds):
            remote.wait_for(proc,log,marker.encode(),seconds)
            print(marker,flush=True)

        def screen(label):
            image=folder/(prefix+'-'+label+'.ppm')
            send('screendump '+image.name)
            time.sleep(2)
            return image.exists() and noble_check.graphical(image.read_bytes())
        try:
            wait('KIRIN - Starting Ubuntu login',3000)
            wait('L420-GUARDS',320)
            wait('NOBLE-GREETER',360)
            for _ in range(40):
                time.sleep(4)
                if screen('greeter'):
                    time.sleep(8)
                    if screen('greeter'):
                        break
            else:
                raise RuntimeError('login screen absent')
            send('sendkey ret')
            time.sleep(10)
            screen('prompt')
            for ch in password:
                send('sendkey '+ch)
                time.sleep(.34)
            send('sendkey ret')
            wait('L420-KEYRING',380)
            if step=='readback':
                wait('L420-AUTOCONNECT',150)
            wait('NOBLE-USER',160)
            painted=False
            for i in range(15):
                time.sleep(5)
                if screen('desktop'):
                    painted=True
                    if i>=5:
                        break
                elif painted:
                    painted=False
            print('Desktop rendered',painted,flush=True)
            wait('NOBLE-POWERDOWN',140)
            wait('Storage safely closed',300)
            check(proc.wait(timeout=140)==0 and painted,'shutdown and rendering')
            check(step!='readback' or b'L420-READBACK' in log.read_bytes(),'readback')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__=='__main__':
    run(*sys.argv[1:])
