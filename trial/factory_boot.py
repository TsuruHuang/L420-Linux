"""Fresh RAM maintenance and Independent entries for a single enrolled L420D."""
import gzip
import ipaddress
import json
import re
import stat
from lab.build import Cpio
from scripts import boot_archive, factory_kit as kit, kirin_packages as pkg, trial_host as host
from trial import build, network_build as net, split_build as split
from trial.system_build import replace

check=pkg.require
UUID=rb'[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}'
STOCK='4c8c8791d7fad92415430066811441bced78bc1b81debc94f16d284aa3f4c10e'
ENTRY=split.daily.KEY
RAM='kirin-factory-ram.gz'
DESKTOP='kirin-factory-root.gz'
BASE='kirin-factory-base.gz'


def bootstrap(path):
    check(path.is_file() and path.resolve()==path.absolute() and path.stat().st_size<250<<20,'bootstrap file')
    blob=path.read_bytes()
    check(pkg.digest(blob)==net.records('wired.json')['image_sha256'],'bootstrap hash')
    busy=boot_archive.members(blob)[1]['bin/busybox'][1]
    check(pkg.digest(busy)==pkg.pins()[pkg.LIB+'busybox'],'lease tool')
    return blob,busy


def support_libraries(rows=None):
    # The minimal bootstrap lacks four runtime libraries required by the vendor client.
    # Copy only the SONAMEs it loads. Never ship the distribution's Wi-Fi executable.
    parts={path:(raw,link) for path,raw,link in (net.package_files() if rows is None else rows)
           if path.startswith('usr/lib/')}
    result={}
    prefix='usr/lib/aarch64-linux-gnu/'
    for name in ('libnl-3.so.200','libnl-genl-3.so.200','libnl-route-3.so.200','libpcsclite.so.1'):
        _,link=parts[prefix+name]
        raw,other=parts[prefix+link]
        check(raw and not other and link.startswith(name+'.'),'wireless support library')
        result['opt/kirin-wifi/'+name]=0o644,raw
    for name in ('usr/lib/firmware/regulatory.db','usr/lib/firmware/regulatory.db.p7s'):
        result[name]=0o644,parts[name][0]
    return result


def network(device,hisi,controller,public,rows=None):
    pkg.verify_device(device)
    check({p:pkg.digest(d) for p,d in hisi.items()}==net.vendor.HISI,'vendor client')
    check(any(ipaddress.IPv4Address(controller) in ipaddress.ip_network(block) for block in
              ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')) and
          re.fullmatch(rb'ssh-ed25519 [a-zA-Z0-9+/]{68}',public),'local pairing')
    files={'etc/kirin/controller':(0o644,controller.encode()),
           'etc/kirin/authorized_keys':(0o644,b'from="'+controller.encode()+b'" '+public+b'\n'),
           'etc/kirin/ssh-local.conf':(0o644,pkg.read('ssh-local.conf'))}
    files.update(support_libraries(rows))
    for name,content in hisi.items():
        files['opt/kirin-wifi/'+name.rsplit('/',1)[-1]]=(
            0o755 if name.endswith('wpa_supplicant') else 0o644,content)
    layer=Cpio()
    for folder in ('vendor','vendor/etc','vendor/firmware','vendor/firmware/hi1105','vendor/firmware/hi1105/pilot'):
        layer.add(folder,mode=stat.S_IFDIR|0o755)
    for name in net.vendor.NAMES:
        layer.add(name,device[name],stat.S_IFREG|0o644)
        files[name]=0o644,device[name]
    layer.add('network.tar',split.workstation_build.tar_bytes(files),stat.S_IFREG|0o600)
    layer.add('TRAILER!!!',mode=0)
    return gzip.compress(layer.raw,mtime=0)


def maintenance(cfg):
    entry,files=split.maintenance.parts(cfg,None)
    src=files[ENTRY][1]
    # Drop every legacy account reader. The maintenance password exists only in RAM.
    src=src[:src.index(b'profile = holder/')] + b"""home = root/'home/ubuntu'


def ram_login(data):
    check(guard['check_layout'](cfg)==data and not holder.is_mount(), 'release')
    print('KIRIN - Temporary maintenance password only. No account will be imported.',flush=True)
    configure(create_password(), False)
""" + src[src.index(b'    check(not home.is_mount() and (home.stat()'):]
    src=replace(src,b'.kirin-jammy-ram',b'.kirin-factory22')
    # A completed split may still need the read-only maintenance desktop for diagnosis.
    src=replace(src,b'    data = protect()',b'''    if Path('/sys/class/block/'+cfg['disk']+'8').exists():
        cfg['parts']=cfg['recovery_parts']
    data = protect()''')
    src=replace(src,b"len(cfg['parts']) == 7",b"len(cfg['parts']) in (7,8)")
    src=replace(src,b"('','1','2','3','4','5','6','7')",b"['',*map(str,range(1,len(cfg['parts'])+1))]",2)
    preview='etc/kirin/preview.json'
    spec=json.loads(files[preview][1])
    spec['recovery_parts']=cfg['recovery_parts']
    files[preview]=0o600,json.dumps(spec,sort_keys=True).encode()
    helper='payload/usr/local/bin/kmaint'
    ssh=replace(files[helper][1],b'test ! -e /sys/class/block/sdd8',b'''test ! -e /sys/class/block/sdd9
if [ -e /sys/class/block/sdd8 ]; then test "$(cat /sys/class/block/sdd8/ro)" = 1; fi''')
    files[helper]=0o755,ssh
    compile(src,'factory-ram','exec')
    files[ENTRY]=0o600,src
    return entry,files


def independent(cfg):
    entry,files=split.root_parts(cfg,None)
    if cfg.get('internet',False):
        # Only the installed desktop may roam away from the Windows pairing LAN.
        radio = replace(files['radio.py'][1],b'ctrl in local.network and any(',b'any(')
        radio = replace(radio,b'    ctrl = ipaddress.IPv4Address(CLIENT.read_text().strip())\n',b'')
        compile(radio,'desktop-radio','exec')
        files['radio.py']=files['radio.py'][0],radio
    src=files[ENTRY][1]
    password=kit.section(pkg.read('l420_boot.py'),b'def create_password():',b'def install():')
    first=b"""require = check
""" + password + b"""
def set_password():
    flag=root/'etc/kirin/first-login'
    if not os.path.lexists(flag):
        return
    check(sys.argv[1]=='tty1' and flag.resolve()==flag and flag.is_file() and
          flag.stat().st_uid==0 and flag.stat().st_mode & 0o777==0o600,'local setup')
    def state():
        return cmd('chroot',str(root),'/usr/bin/passwd','-S','ubuntu').split()[1]
    if state()=='L':
        print('KIRIN - Set your permanent Ubuntu password for ubuntu.',flush=True)
        sp.run(['chroot',str(root),'/usr/sbin/chpasswd'],input=b'ubuntu:'+create_password()+b'\\n',
               capture_output=True,check=True,timeout=90)
    check(state()=='P','password not set')
    os.sync()
    flag.unlink()
    os.sync()


def first_login():
    if not os.path.lexists(root/'etc/kirin/first-login'):
        return
    cmd('mount','--bind','/dev',str(root/'dev'))
    try:
        cmd('mount','-t','proc','proc',str(root/'proc'))
        try:
            set_password()
        finally:
            cmd('umount',str(root/'proc'))
    finally:
        cmd('umount',str(root/'dev'))


"""
    src=replace(src,b'def boot():',first+b'def boot():')
    src=replace(src,b"        marker = root/'etc/kirin/partition-v1'",b"""        ready = root/'etc/kirin/factory-ready'
        check(ready.resolve()==ready and ready.is_file() and ready.stat().st_uid==0 and
              ready.read_bytes()==cfg['volume'].encode(),'factory verification incomplete')
        marker = root/'etc/kirin/partition-v1'""")
    src=replace(src,b'    enter()\n',b'    first_login()\n    enter()\n')
    compile(src,'factory-root','exec')
    files[ENTRY]=0o600,src
    return entry,files


def menu_template(stock):
    # A factory restore can leave a blank line inside the empty os-prober block.
    # Normalize only that block, after the kernel stanza used below.
    begin=b'### BEGIN /etc/grub.d/30_os-prober ###\n'
    end=b'### END /etc/grub.d/30_os-prober ###\n'
    return re.sub(UUID,b'UUID',stock.replace(begin+b'\n'+end,begin+end,1))


def menu(stock,boot_id,root_id):
    check(pkg.digest(menu_template(stock))==STOCK,'unrecognized UOS menu format')
    lines=stock.decode().splitlines()
    check(all(line.split()[-1]==boot_id for line in (lines[130],lines[132]))
          and lines[134].split()[2]=='root=UUID='+root_id,'UOS boot mapping')
    kernel=lines[134].split()
    drop={'root','resume','systemd.force-hibernate','fsck.repair','fsck.mode','quiet','splash',
          'plymouth.ignore-serial-consoles','loglevel','ro'}
    check(kernel[:2]==['linux',host.boot.KERNEL[5:]],'UOS kernel')
    common=' '.join(w for w in kernel if w.split('=')[0] not in drop)+' console=tty0 loglevel=4 '
    body=['# L420D Jammy','set timeout_style=menu','set timeout=20']
    for title,name,flags in [('Install RAM',RAM,split.maintenance.FLAGS),
                             ('Independent',DESKTOP,split.FLAGS)]:
        body.extend([f"menuentry 'Ubuntu 22.04 {title}' --class gnu-linux --class os "
                     f"$menuentry_id_option '{name[:-3]}' {{", *lines[123:134],
                     '    '+common+flags, '    initrd /'+BASE+' /'+name,'    boot','}'])
    result=('\n'.join(body)+'\n').encode()
    check(result.count(b' noresume ')==2 and b'resume=' not in result and b'set default' not in result
          and len(result)<8192,'unsafe menu')
    return result
