"""Separate developer entry for an already partitioned machine. Never part of the wizard."""
import json
import textwrap
from scripts import factory_kit as kit, factory_prepare as prep, kirin_packages as pkg
from trial import factory_boot as boot
from trial.system_build import replace

MEDIA=pkg.ROOT/'references/portable-v2/L420-Ubuntu-22.04/media'
LAYER='kirin-test22.gz'
FLAGS=boot.split.FLAGS+' kirin_test22'
check=pkg.require


def ssh_helper():
    # Jammy coreutils 8.32 prints '?' for stat %r. Check both device and bind root.
    return replace(pkg.read('partition_ssh.sh'),
        b"""test "$(findmnt -nro SOURCE,FSTYPE -M /)" = '/dev/sdd8 ext4'""",
        b"""grep -qw kirin_test22 /proc/cmdline
test "$(findmnt -nro FSROOT,FSTYPE -M /)" = '/root/.kirin-test22/rootfs ext4'
test "$(findmnt -nrvo SOURCE -M /)" = /dev/sdd5
test "$(cat /sys/class/block/sdd8/ro)" = 1""")


def bundle():
    raw=prep.load_pack(pkg.ROOT/'references/jammy/factory22'/prep.PACK_NAME)
    device=prep.driver_bytes(raw)
    for name in prep.vendor_radio.HISI:
        del device[name]
    _,device[pkg.LIB+'busybox']=boot.bootstrap(MEDIA/'kirin-ubuntu-ram.gz')
    files,plan=pkg.release(pkg.components(device))
    check(plan['packages']==boot.net.records('kirin-packages.json')['package_sha256'],'release drift')
    files.update({'kssh':(0o600,ssh_helper()),'profile.py':(0o600,pkg.read('independent/factory_profile.py')),
                  'plan.json':(0o600,json.dumps(plan,sort_keys=True).encode())})
    return {'test22/'+name:item for name,item in files.items()}


def parts(cfg):
    check(len(cfg['parts'])==8 and (cfg['bytes'],cfg['sha256'])==kit.MEDIA,'layout or media')
    entry,files=boot.independent(cfg)
    entry=replace(entry,b'    trap - EXIT',b'    grep -qw kirin_test22 /proc/cmdline\n    trap - EXIT')
    entry=entry.replace(b'Ubuntu 22.04 Desktop',b'Ubuntu 22.04 Test')
    layout=replace(files['layout.py'][1],b"disk+'8'",b"disk+'5'")
    layout=replace(layout,b"spec['volume']",b"spec['data']")
    files['layout.py']=0o600,layout
    files['etc/kirin/preview.json']=0o600,json.dumps(cfg,sort_keys=True).encode()
    files.update(bundle())
    src=files[boot.ENTRY][1]
    load=kit.section(pkg.read('jammy_ram.py'),b'def load(data):',b'def radio():')
    load=replace(load,b'    holder.mkdir(mode=0o700)\n',b'')
    load=replace(load,b'Data unmounted. RAM ONLY.',b'Desktop source verified.')
    storage=pkg.read('factory_storage.py')
    setup=kit.section(storage,b'@contextlib.contextmanager',b'def populate():')
    copy=kit.section(storage,b"            progress('copy GNOME",b'    idle(new)')
    # The early kernel clock may still be at the Unix epoch. Keep real extraction errors visible.
    copy=replace(copy,b'tar --numeric-owner --acls',b'tar --warning=no-timestamp --numeric-owner --acls')
    setup+=b'def copy_and_install():\n'+textwrap.indent(textwrap.dedent(copy.decode()),'    ').encode()
    tail=src[src.index(b"if __name__"):]
    tail=replace(tail,b"if Path('/layout.py').is_file() and root.is_mount():",
                 b"""for mount in (root,ram,holder):
        if not Path('/layout.py').is_file() or not os.path.ismount(mount) and not any(
                row.split()[4]==str(mount) for row in Path('/proc/self/mountinfo').read_text().splitlines()):
            continue""")
    tail=replace(tail,b"'--recursive',str(root)",b"'--recursive',str(mount)")
    body=src[:src.index(b'def boot():')]+load+pkg.read('test22_root.py')+b'\n'+setup+tail
    compile(body,'test22','exec')
    compile(layout,'test22-layout','exec')
    check(not any(k in body for k in (b'mke2fs',b'resize2fs',b'wipefs',b'sfdisk',b'--lazy')),'storage scope')
    files[boot.ENTRY]=0o600,body
    return entry,files
