"""Small native-boot overlay for the existing, verified L420 network initramfs."""
import gzip
import io
import json
import stat
import tarfile

from lab.build import Cpio, check
from scripts import noble_media as media
from scripts.boot_archive import members
from trial import workstation_build as w, system_build as system

HERE = system.HERE
FLAGS = (system.FLAGS.replace('systemd.unit=kirin.target ', '').replace('kirin_ethernet ', '')
         .replace('rdinit=/system-init', 'kirin_noble net.ifnames=0 ipv6.disable=1 rdinit=/noble-init'))


def core(cfg, base):
    archive = members(system.addon(cfg, base, managed=True, linked=True))[1]
    with tarfile.open(fileobj=io.BytesIO(archive['system.tar'][1])) as src:
        disk = src.extractfile('usr/local/sbin/kirin-home').read()
    disk = system.replace(disk, b"Path('/run/kirin-private')", b"Path('/storage')")
    disk += b'\n'+(HERE/'home_reserve.py').read_bytes()
    boot = (HERE/'l420_boot.py').read_bytes()
    sources = {name:values[1:] for name,values in media.LAYERS.items()}
    files = {'usr/local/sbin/kirin-home':(0o600,disk),
             'usr/local/sbin/kirin-system':(0o600,boot),
             'etc/kirin/home.json':(0o600,json.dumps(cfg).encode()),
             'etc/kirin/sources.json':(0o600,json.dumps(sources).encode()),
             'shutdown':(0o755,b'#!/usr/bin/python3 -ISBu\n'+boot)}
    return archive['system-init'][1],files


def pack(entry,files,drivers=None):
    c = Cpio()
    for name,raw in (drivers or {}).items():
        c.add(name,raw)
    c.add('system.tar',w.tar_bytes(files),stat.S_IFREG|0o600)
    c.add('noble-init',entry)
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(c.raw),mtime=0)


def support(files):
    network = (HERE/'network.py').read_bytes()
    address = network[:network.index(b'def serve(')]
    radio = address+network[network.index(b'def radio('):network.index(b'def main(')]
    guard, = [line for line in radio.splitlines() if b'if uid!=1000' in line]
    radio = system.replace(radio,guard,b'                if uid!=1000:')
    radio = system.replace(radio,b"if not serve('wlan0'):",b"if not address('wlan0'):")
    radio = system.replace(radio,br'option domain_name_servers\noption routers\n',br'nogateway\n')
    debug = (HERE/'desk_debug.py').read_bytes()
    for old,new in [(b'kirin_gnome',b'kirin_noble'),(b'tmpfs',b'ext4'),
                    (b'/panel/network.py',b'/usr/local/lib/kirin/network.py'),
                    (b'/usr/sbin/sshd',b'/usr/local/lib/kirin/sshd'),
                    (b'/panel/gnome-sshd.conf',b'/etc/kirin/debug.conf'),
                    (b"Path('/run/desktop-lan').is_file()",b"Path('/sys/class/net/wlan0').exists()")]:
        debug = system.replace(debug,old,new)
    desktop = (b'[Desktop Entry]\nType=Application\nName=Kirin Wi-Fi\nIcon=network-wireless\n'
               b'Categories=Settings;Network;\nExec=/usr/local/bin/wifi')
    files.update({
        'setup.py':(0o600,(HERE/'l420_setup.py').read_bytes()),
        'radio.py':(0o600,radio),
        'payload/etc/X11/xorg.conf.d/20-l420.conf':(0o644,(HERE/'panel_kms.conf').read_bytes()),
        'payload/usr/local/bin/wifi':(0o755,(HERE/'l420_wifi.py').read_bytes()),
        'payload/usr/share/applications/kirin-wifi.desktop':(0o644,desktop+b'\n'),
        'payload/etc/xdg/autostart/kirin-wifi.desktop':(0o644,desktop+b' --login\n'),
        'payload/etc/kirin/debug.conf':(0o600,(HERE/'ssh-local.conf').read_bytes().replace(
            b'/run/kirin-ssh/',b'/run/gnome-sshd/')),
        'payload/usr/local/lib/kirin/network.py':(0o644,address),
        'payload/usr/local/lib/kirin/debug.py':(0o644,debug),
        'payload/usr/local/bin/debug':(0o755,b'#!/bin/sh\nexec /usr/bin/python3 -ISB /usr/local/lib/kirin/debug.py\n')
    })
    for name,(_,raw) in files.items():
        if name.endswith(('.py','/wifi','/kirin-system','/kirin-home','shutdown')):
            compile(raw,name,'exec')


def signature(base):
    # Same archive content tested in the lab, independent of the private volume IDs.
    from hashlib import sha256
    entry,files = core({},base)
    support(files)
    return sha256(FLAGS.encode()+pack(entry,files)).hexdigest()


def addon(cfg,base):
    check(cfg['disk']=='sdd' and cfg['parts']==system.home.PARTS and
          (cfg['size'],cfg['system_size'])==(system.home.SIZE,system.SIZE),'field layout')
    entry,files = core(cfg,base)
    support(files)
    return pack(entry,files)
