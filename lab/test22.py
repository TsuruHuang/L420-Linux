"""No NIC, synthetic 8-partition disk. Never produce a deployable layer in this module."""
import gzip
import re
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path
from lab import build, factory_flow, oem_compat as sim
from trial import test22_build as test
from trial.system_build import replace

check=build.check
boot=test.boot

SEED=factory_flow.INIT.split(b'if grep -qw factory_lab_create')[0]+b"""
grep -qw test22_seed /proc/cmdline
test -b /dev/vda8
test "$(blockdev --getro /dev/vdb)" = 1
mke2fs -q -t ext4 -U UUID_DATA -b 4096 -i 65536 -E nodiscard,lazy_itable_init=1,lazy_journal_init=1 /dev/vda5
mount -t ext4 /dev/vda5 /newroot
mkdir -m 700 /newroot/root /newroot/root/.kirin-jammy-ram
echo preserved > /newroot/original
dd if=/dev/vdb of=/newroot/root/.kirin-jammy-ram/jammy.squashfs bs=4M
chmod 600 /newroot/root/.kirin-jammy-ram/jammy.squashfs
echo ANCHOR=$(stat -c %i /newroot/root)
umount /newroot
echo SEED-OK
trap - EXIT
exec poweroff -f
"""
VERIFY=factory_flow.INIT.split(b'if grep -qw factory_lab_create')[0]+b"""
grep -qw test22_check /proc/cmdline
test "$(blockdev --getro /dev/vda)" = 1
test ! -e /dev/vdb
e2fsck -fn /dev/vda5
mount -t ext4 -o ro,noload /dev/vda5 /newroot
grep -qx preserved /newroot/original
test -f /newroot/root/.kirin-test22/rootfs/home/ubuntu/.account-test
umount /newroot
echo DATA-OK
trap - EXIT
exec poweroff -f
"""
UNIT="""[Unit]
Description=Test shutdown
DefaultDependencies=no
[Service]
Type=oneshot
StandardOutput=tty
TTYPath=/dev/console
ExecStart=/bin/dash -c '/bin/dash -e /run/check-kssh-root && echo KSSH-ROOT-OK || echo KSSH-ROOT-FAILED'
ExecStart=/usr/bin/echo TEST22-SYSTEMD
ExecStart=/usr/bin/systemctl --no-block poweroff
"""


def run(folder,initrd,flags,marker,seed=False,readonly=False):
    sim.fixture(folder)
    (folder/'boot.cpio').write_bytes(initrd)
    args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','4',
          '-m','6144','-display','none','-no-user-config','-nodefaults','-nic','none',
          '-monitor','none','-serial','stdio','-no-reboot','-kernel',build.CACHE/'generic.kernel',
          '-initrd','boot.cpio','-append','console=ttyAMA0 loglevel=4 '+flags,
          '-drive','file=target.raw,format=raw,if=none,id=target'+(',readonly=on' if readonly else ''),
          '-device','virtio-blk-device,drive=target,logical_block_size=4096,physical_block_size=4096,discard=off,write-zeroes=off']
    if seed:
        media=test.MEDIA/'jammy.squashfs'
        check(media.resolve()==media and media.stat().st_size==test.kit.MEDIA[0] and
              test.pkg.digest(media.read_bytes())==test.kit.MEDIA[1],'read-only source')
        args[-4:-4]=['-drive','file='+str(media)+',format=raw,if=none,id=media,readonly=on',
               '-device','virtio-blk-device,drive=media']
    print('Starting',marker,flush=True)
    with (folder/'console.log').open('wb') as log:
        proc=subprocess.run(args,cwd=folder,input=b'\n',stdout=log,stderr=subprocess.STDOUT,timeout=900)
    proc.stdout=(folder/'console.log').read_bytes()
    print(proc.stdout[-1700:].decode(errors='replace'),flush=True)
    check(proc.returncode==0 and marker in proc.stdout and b'Kernel panic' not in proc.stdout and
          b'KIRIN STOP' not in proc.stdout,'virtual boot')
    sim.fixture(folder)
    return proc.stdout


def minimal(script):
    c=build.Cpio()
    c.add('lab22',script)
    c.add('TRAILER!!!',mode=0)
    return (build.CACHE/'generic.cpio').read_bytes()+c.raw


def simulate():
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='functional-') as tmp:
        folder=Path(tmp)
        sim.seed(folder)
        swap,data=uuid.uuid4(),uuid.uuid4()
        with (folder/'target.raw').open('r+b') as f:
            f.seek(sim.parts()[6][0]*512+1036)
            f.write(swap.bytes)
            f.seek(sim.parts()[6][0]*512+4086)
            f.write(b'SWAPSPACE2')
        log=run(folder,minimal(SEED.replace(b'UUID_DATA',str(data).encode())),
                'rdinit=/lab22 noresume test22_seed',b'SEED-OK',seed=True)
        cfg=dict(disk='vda',parts=sim.parts(),anchor=int(re.search(rb'ANCHOR=(\d+)',log)[1]),
                 data=str(data),swap=str(swap),bytes=test.kit.MEDIA[0],sha256=test.kit.MEDIA[1],
                 volume=str(uuid.uuid4()))
        entry,files=test.parts(cfg)
        src=files[boot.ENTRY][1]
        src=replace(src,b'    radio()\n',b"    check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'lab')\n")
        src=replace(src,b"sys.argv[1]=='tty1'",b"sys.argv[1]=='ttyAMA0'")
        src=replace(src,b'def create_password():',b'def create_password():\n    return os.urandom(24).hex().encode()')
        src=replace(src,b"    Path('/oldroot').mkdir",b"""    units=root/'run/systemd/system'
    units.mkdir(parents=True)
    code=(root/'usr/local/bin/kssh').read_bytes()
    guards=code[code.index(b'grep -qw kirin_partition '):code.index(b'cd /run/initramfs')]
    check(b'/dev/sdd5' in guards and b'sdd8/ro' in guards,'expected Test guards')
    (root/'run/check-kssh-root').write_bytes(guards.replace(b'sdd',b'vda'))
    (units/'test22.service').write_text("""+repr(UNIT).encode()+b""")
    Path('/oldroot').mkdir""")
        src=replace(src,b'    enter()\n',b"""    check(all(Path('/sys/class/block/vda'+str(i)+'/ro').read_text().strip()=='1' for i in (1,2,3,4,6,7,8)),'guard')
    check(cmd('chroot',str(root),'/usr/bin/passwd','-S','ubuntu').split()[1]=='P','locked')
    check(not (root/'run/profile.py').exists() and not (root/'etc/kirin/first-login').exists(),'first run')
    record=root/'home/ubuntu/.account-test'
    digest=hashlib.sha256((root/'etc/shadow').read_bytes()).digest()
    if 'second_pass' in args:
        check(ready and record.read_bytes()==digest,'lost account')
    else:
        check(not ready,'duplicate tree')
        record.write_bytes(digest)
    print('ACCOUNT-OK',flush=True)
    enter()
""")
        src=replace(src,b'        report(error)\n    for mount',b'        import traceback; traceback.print_exc(); libc.reboot(0x4321fedc)\n        report(error)\n    for mount')
        compile(src,'lab22','exec')
        files[boot.ENTRY]=0o600,src
        c=build.Cpio()
        c.add('network.tar',bytes(10240),stat.S_IFREG|0o600)
        c.add('TRAILER!!!',mode=0)
        initrd=boot.bootstrap(test.MEDIA/'kirin-ubuntu-ram.gz')[0]+gzip.compress(c.raw)+boot.split.maintenance.pack(entry,files)
        for suffix in ('',' second_pass'):
            log=run(folder,initrd,test.FLAGS+' systemd.unit=test22.service'+suffix,b'TEST22-SYSTEMD')
            check(b'KSSH-ROOT-OK' in log and b'KSSH-ROOT-FAILED' not in log,'kssh root guards')
            check(b'ACCOUNT-OK' in log and (b'copy GNOME' in log)==(not suffix),'provisioning')
            run(folder,minimal(VERIFY),'rdinit=/lab22 noresume test22_check',b'DATA-OK',readonly=True)


if __name__=='__main__':
    simulate()
