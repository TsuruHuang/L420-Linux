"""Offline package rehearsal on a read-only Jammy squashfs with a disposable RAM upper."""
from pathlib import Path
import inspect
import subprocess
import tempfile
from lab import build, jammy_shape, noble_check
from scripts.boot_archive import members
from scripts import jammy_apps, jammy_media
from trial import stage_root

BOOT=b"""#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LC_ALL=C
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
trap 'echo APPS-FAILED; poweroff -f' EXIT
grep -qw kirin_apps_lab /proc/cmdline
grep -q linux,dummy-virt /proc/device-tree/compatible
test "$(ls /sys/class/net)" = lo
test "$(ls /dev/vd*)" = /dev/vda
test "$(blockdev --getro /dev/vda)" = 1
mkdir -p /lower /upper /work /newroot
mount -t squashfs -o ro /dev/vda /lower
/bin/busybox insmod /overlay.ko
mount -t overlay -o lowerdir=/lower,upperdir=/upper,workdir=/work overlay /newroot
for dir in sys dev proc; do mount --bind /$dir /newroot/$dir; done
mount -t tmpfs tmpfs /newroot/run
cp /test.py /newroot/run/test.py
inside() { /bin/busybox chroot /newroot "$@"; }
cp /defaults.py /newroot/run/defaults.py
inside python3 -ISBu /run/defaults.py
inside python3 -ISBu /run/test.py install </packages
test "$(inside sqlite3 :memory: 'select 6*7')" = 42
inside python3 -ISBu /run/test.py remove-demo </dev/null
test ! -e /newroot/usr/bin/gtk3-demo
echo APPS-PASS
trap - EXIT
poweroff -f
"""


def display_test():
    source = '\n'.join(inspect.getsource(fn) for fn in (stage_root.cmd,stage_root.compile_desktop_defaults))
    return (source + r"""
import subprocess as sp
import shutil
from pathlib import Path
def check(ok, reason):
    if not ok: raise ValueError(reason)
check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(), 'fixture')
check(cmd('findmnt','-nro','FSTYPE','-M','/run')==b'tmpfs','RAM')
target=Path('/run/display-test')
relative='usr/share/glib-2.0/schemas'
folder=target/relative
shutil.copytree(Path('/')/relative,folder)
(folder/'99_kirin.gschema.override').write_text(
    '[org.gnome.desktop.interface]\nenable-animations=false\n[org.gnome.desktop.session]\nidle-delay=0\n')
def delay():
    return cmd('/usr/bin/env','GSETTINGS_BACKEND=memory','/usr/bin/gsettings','--schemadir',
               str(folder),'get','org.gnome.desktop.session','idle-delay')
check(delay()==b'uint32 300','expected uncompiled Jammy defaults')
compile_desktop_defaults(target)
check(delay()==b'uint32 0','idle policy')
check(cmd('/usr/bin/env','GSETTINGS_BACKEND=memory','/usr/bin/gsettings','get',
          'org.gnome.desktop.session','idle-delay')==b'uint32 300','original unchanged')
print('DISPLAY-PASS 300 -> 0',flush=True)
""").encode()


def run():
    plan=jammy_apps.prepare()
    src=(build.LAB.parent/'trial/partition_apps.py').read_bytes().replace(b'\r\n',b'\n')
    test=src[:src.index(b'def guard():')]+b"""def guard():
    check(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'fixture')
    check(call('findmnt','-nro','FSTYPE','-M','/')=='overlay','RAM')
    check(not call('dpkg','--audit'),'audit')
""" + src[src.index(b'def installed():'):]+b'\nrun('+repr(plan).encode()+b',sys.argv[1])\n'
    compile(test,'apps','exec')
    media=jammy_shape.MEDIA
    build.check(media.resolve()==media and media.is_relative_to(build.CACHE.parent)
                and (media.stat().st_size,jammy_media.digest(media))==jammy_shape.PIN,'read-only desktop')
    c=build.Cpio()
    c.add('overlay.ko',members(noble_check.fixture(''))[1]['overlay.ko'][1])
    c.add('app-test',BOOT)
    c.add('defaults.py',display_test())
    c.add('test.py',test)
    c.add('packages',b''.join((jammy_apps.FOLDER/(name+'.deb')).read_bytes() for name in sorted(plan)))
    c.add('TRAILER!!!',mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='apps-') as tmp:
        boot=Path(tmp)/'apps.cpio'
        boot.write_bytes((build.CACHE/'generic.cpio').read_bytes()+c.raw)
        print('Disposable bytes',boot.stat().st_size,flush=True)
        args=[build.QEMU,'-machine','virt,gic-version=3','-cpu','max','-smp','2','-m','3072',
              '-no-user-config','-nodefaults','-nic','none','-monitor','none','-display','none',
              '-no-reboot','-serial','stdio','-kernel',build.CACHE/'generic.kernel','-initrd',boot,
              '-append','console=ttyAMA0 loglevel=4 noresume panic=1 kirin_apps_lab rdinit=/app-test',
              '-drive',f'file={media},if=none,id=desktop,format=raw,readonly=on',
              '-device','virtio-blk-device,drive=desktop']
        p=subprocess.run(args,cwd=tmp,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT,timeout=250)
        print(p.stdout[-1300:].decode(errors='replace'))
        build.check(p.returncode==0 and b'APPS-PASS' in p.stdout and b'APPS-FAILED' not in p.stdout
                    and b'DISPLAY-PASS 300 -> 0' in p.stdout,
                    'offline install and remove')


if __name__=='__main__':
    run()
