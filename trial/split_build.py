"""Independent root, plus small boot layers for the previous three profiles."""
import gzip
import json
import stat
import uuid

from lab.build import Cpio, check
from scripts.boot_archive import members
from trial import jammy_daily_build as daily, partition_ram_build as maintenance
from trial import reserve_build, workstation_build, network_build
from trial.system_build import replace

FLAGS = daily.FLAGS.replace('kirin_daily','kirin_partition')
HERE = daily.old.ram.HERE


def root_parts(cfg, base):
    check(len(cfg['parts'])==8 and cfg['volume'] not in (cfg['data'],cfg['swap']) and
          str(uuid.UUID(cfg['volume']))==cfg['volume'],'dedicated root identity')
    entry, files = maintenance.parts(cfg,base)
    # Use the same vendor process and pivot as Daily. No backing file, Data mount or shutdown hook.
    src = files[daily.KEY][1]
    init = src[:src.index(b'def protect():')]
    init += src[src.index(b'def radio():'):src.index(b'def configure(')]
    init += src[src.index(b'def enter():'):src.index(b'def report(')]
    init += src[src.index(b'def report('):src.index(b'"""Read the signed-source')]
    init += (HERE/'partition_boot.py').read_bytes().replace(b'\r\n',b'\n')
    compile(init,'dedicated','exec')
    layout = files['layout.py'][1]
    layout = replace(layout,b"    data=Path('/dev/'+disk+'5')",b"    data=Path('/dev/'+disk+'8')")
    layout = replace(layout,b"clean_ext4(data,spec['data'])",b"clean_ext4(data,spec['volume'])")
    compile(layout,'dedicated-layout','exec')
    head = replace(entry,b'kirin_data_check',b'kirin_partition')
    head = replace(head,b'    /bin/busybox cp /bin/busybox /newroot/payload/usr/local/lib/kirin/busybox\n',b'')
    wanted = {k:cfg[k] for k in ('disk','parts','swap','volume')}
    return head, {daily.KEY:(0o600,init), 'radio.py':files['radio.py'], 'layout.py':(0o600,layout),
                  'etc/kirin/preview.json':(0o600,json.dumps(wanted,sort_keys=True).encode())}


def fallback(cfg, base, ram):
    check(len(cfg['parts'])==8, 'fallback layout')
    entry, files = (maintenance if ram else daily).parts(cfg,base)
    src = replace(files[daily.KEY][1],b"len(cfg['parts']) == 7",b"len(cfg['parts']) == 8")
    if ram:
        src = replace(src,b"('','1','2','3','4','5','6','7')",b"('','1','2','3','4','5','6','7','8')",2)
        ssh = replace(maintenance.SSH,b'sdd6 sdd7;',b'sdd6 sdd7 sdd8;')
        ssh = replace(ssh,b'test ! -e /sys/class/block/sdd8',b'test ! -e /sys/class/block/sdd9')
        files['payload/usr/local/bin/kmaint'] = (0o755,ssh)
    else:
        src = replace(src,b"('1','2','3','4','6','7')",b"('1','2','3','4','6','7','8')")
    compile(src,'fallback','exec')
    files[daily.KEY] = (0o600,src)
    if ram:
        return maintenance.pack(entry,files)
    # Load the unmodified Daily archive first to reuse its Codex tarball.
    layer = Cpio()
    layer.add('daily8.tar',workstation_build.tar_bytes(files),stat.S_IFREG|0o600)
    layer.add('daily8-init',replace(entry,b'/system.tar',b'/daily8.tar'))
    layer.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(layer.raw),mtime=0)


def station(cfg, old):
    entry = members(old)[1]['reserve-init'][1]
    updated = replace(entry,b'/reserve.tar -C /newroot',
                      b'/reserve.tar -C /newroot\ntar --numeric-owner -xpf /station8.tar -C /newroot')
    layer = Cpio()
    layer.add('station8-init',updated)
    layer.add('station8.tar',workstation_build.tar_bytes({'etc/kirin/home.json':
              (0o600,json.dumps(cfg,sort_keys=True).encode())}),stat.S_IFREG|0o600)
    layer.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(layer.raw),mtime=0)


def rescue(base):
    # Phone-home free. No password or private key in the archive. Require the keyboard,
    # a one-boot password and the pre-enrolled controller key for remote administration.
    entry = members(base)[1]['network-init'][1]
    entry = replace(entry,b'    sleep 10\n    /bin/busybox reboot -f',
                    b"    echo 'STOP. ENTER after confirmation.'\n    read -r reply || exit 1\n    /bin/busybox reboot -f")
    entry = replace(entry,b'test -x /newroot/sbin/init',b"""grep -qw kirin_recovery /proc/cmdline
tar --numeric-owner -xpf /recovery.tar -C /newroot
test -x /newroot/sbin/init""")
    entry = replace(entry,b'/usr/local/sbin/kirin-init',b'/recovery.py')
    setup = (HERE/'l420_boot.py').read_bytes().replace(b'\r\n',b'\n')
    password = setup[setup.index(b'def create_password():'):setup.index(b'def install():')]
    body = b"""from pathlib import Path
import os,sys,subprocess as sp,signal
def require(ok,message):
    if not ok: raise ValueError(message)
""" + password + b"""
def start():
    require(sys.argv[1:]==['tty1'] and os.getpid()==1 and os.getuid()==0, 'local console')
    flags = Path('/proc/cmdline').read_text().split()
    require({'noresume','kirin_recovery','kirin_remote'}<=set(flags) and 'kirin_home' not in flags,'mode')
    require(len(Path('/proc/swaps').read_text().splitlines())==1 and
            not any(line.startswith('/dev/') for line in Path('/proc/mounts').read_text().splitlines()),'RAM only')
    print('KIRIN - Recovery only. Password valid for this RAM session only.',flush=True)
    pw=create_password()
    sp.run(['usermod','-aG','sudo','ubuntu'],check=True,capture_output=True)
    sp.run(['chpasswd'],input=b'ubuntu:'+pw+b'\\n',capture_output=True,check=True)
    del pw
    os.execv('/usr/bin/python3',['python3','-ISBu','/usr/local/sbin/kirin-init','tty1'])
try:
    start()
except BaseException:
    print('KIRIN STOP - Emergency console unavailable. No disk mounted.',flush=True)
    while True: signal.pause()
"""
    compile(body,'recovery','exec')
    layer = Cpio()
    layer.add('recovery-init',entry)
    layer.add('recovery.tar',workstation_build.tar_bytes({'recovery.py':(0o600,body)}),stat.S_IFREG|0o600)
    layer.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(layer.raw),mtime=0)


def menus(old):
    prefix, first, second, third = old.split(b'menuentry ')
    def change(block, changes):
        for a,b in changes:
            block = replace(block,a,b)
        return b'menuentry '+block
    dedicated = change(first,[(b'Ubuntu 22.04 Daily',b'Ubuntu 22.04 Independent'),
                              (b"'kirin-daily'",b"'kirin-partition'"),
                              (daily.FLAGS.encode(),FLAGS.encode()),(b'/kirin-daily.gz',b'/kirin-partition.gz')])
    emergency_flags = network_build.FLAGS.replace('panic=20','panic=0').replace(
        'kirin_ethernet ','').replace('/network-init','/recovery-init kirin_recovery')
    emergency = change(first,[(b'Ubuntu 22.04 Daily',b'Ubuntu Recovery RAM'),
                              (b"'kirin-daily'",b"'kirin-recovery'"),
                              (daily.FLAGS.encode(),emergency_flags.encode()),
                              (b'/kirin-daily.gz',b'/kirin-recovery.gz')])
    a = change(first,[(b'/jammy-ram-init',b'/daily8-init'),(b'/kirin-daily.gz',b'/kirin-daily.gz /kirin-daily8.gz')])
    b = change(second,[(b'/reserve-init',b'/station8-init'),(b'/kirin-reserve.gz',b'/kirin-reserve.gz /kirin-station8.gz')])
    c = change(third,[(b'/kirin-data-check.gz',b'/kirin-check8.gz')])
    interim = old+emergency
    # Keep the one-session recovery console out of the day-to-day menu.
    final = prefix+dedicated+a+b+c
    for menu,n in ((interim,4),(final,4)):
        check(menu.count(b'menuentry ')==menu.count(b' noresume ')==menu.count(b'initrd ')==n and
              b'resume=' not in menu and len(menu)<8192 and menu.startswith(prefix),'menu structure')
    return interim,final
