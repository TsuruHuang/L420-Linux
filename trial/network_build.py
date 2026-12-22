"""Private per-device RAM image, built from the verified Ethernet image and a narrow local overlay."""
import gzip
import io
import json
import re
import stat
import ipaddress
import subprocess as sp
import tarfile
from pathlib import Path

from lab.build import Cpio, check
from scripts import offline_net, vendor_radio as vendor
from scripts.collect import digest, ROOT
from trial.build import HERE, CACHE, LAN_FLAGS

DIR = vendor.CACHE
OUT = DIR/'kirin-net.gz'
CANDIDATE = DIR/'candidate'
WIRELESS = DIR/'wireless'
FLAGS = LAN_FLAGS+' kirin_remote rdinit=/network-init'


def identity(directory=None):
    import win32crypt
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, PrivateFormat, NoEncryption, load_ssh_private_key
    path=(DIR if directory is None else directory)/'client.dpapi'
    if not path.exists():
        raw=Ed25519PrivateKey.generate().private_bytes(Encoding.PEM,PrivateFormat.OpenSSH,NoEncryption())
        encrypted=win32crypt.CryptProtectData(raw,'Kirin Ubuntu SSH client',None,None,None,1)
        with path.open('xb') as f:
            f.write(encrypted)
    _,raw=win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,1)
    key=load_ssh_private_key(raw,password=None)
    pub=key.public_key().public_bytes(Encoding.OpenSSH,PublicFormat.OpenSSH)
    return raw,pub


def records(name):
    return json.loads((ROOT/'evidence'/name).read_text(encoding='utf8'))


def wireless_build():
    """Retain the installed network image. Add only the two replacement wireless helpers."""
    previous=(CANDIDATE/OUT.name).read_bytes()
    check(digest(previous)==records('network.json')['network2']['image']['sha256'],'base mismatch')
    WIRELESS.mkdir(exist_ok=True)
    layer=Cpio()
    layer.add('wireless-helper',(HERE/'network.py').read_bytes())
    layer.add('wireless-cli',(HERE/'wifi.py').read_bytes())
    anchor=b'test -x /newroot/sbin/init'
    early=(HERE/'early.sh').read_bytes()
    check(early.count(anchor)==1,'init anchor')
    layer.add('network-init',early.replace(anchor,b'tar --numeric-owner -xpf /network.tar -C /newroot\n'
              b'cat /wireless-helper > /newroot/usr/local/sbin/kirin-net\n'
              b'cat /wireless-cli > /newroot/usr/local/bin/wifi\n'+anchor))
    layer.add('TRAILER!!!',mode=0)
    updated=previous+gzip.compress(bytes(layer.raw),mtime=0)
    check(not (WIRELESS/'installed.json').exists(),'preserve active version')
    (WIRELESS/OUT.name).write_bytes(updated)
    report=json.loads((CANDIDATE/'built.json').read_text())
    report.update(image_sha256=digest(updated),size=len(updated),base_sha256=digest(previous),
                  overlay_sha256=digest(layer.raw))
    (WIRELESS/'built.json').write_text(json.dumps(report,indent=2))


def package_files():
    locked=records('offline-net.json')['manifest']['packages']
    for rec in locked.values():
        path=offline_net.CACHE/Path(rec['Filename']).name
        offline_net.verify(path,rec)
        names=sp.check_output(['tar','-tf',path]).decode().splitlines()
        name,=[n for n in names if n in ('data.tar','data.tar.zst','data.tar.xz')]
        with tarfile.open(fileobj=io.BytesIO(sp.check_output(['tar','-xOf',path,name]))) as src:
            for m in src:
                dest=m.name.removeprefix('./')
                if dest.startswith('lib/firmware/'):
                    dest='usr/'+dest
                if not re.fullmatch(r'usr/(?:sbin/(?:iw|rfkill|wpa_cli|wpa_supplicant)|lib/firmware/regulatory\.db(?:\.p7s)?|lib/aarch64-linux-gnu/lib(?:nl[-a-z0-9]+|pcsclite)\.so[.0-9]+)',dest):
                    continue
                if m.issym():
                    check('/' not in m.linkname and '..' not in m.linkname,'library link')
                    yield dest,None,m.linkname
                elif m.isfile():
                    yield dest,src.extractfile(m).read(),None


def build(*,candidate=False):
    check(candidate, 'first network image archived; use --candidate for the new stack')
    output_dir=CANDIDATE if candidate else DIR
    output_dir.mkdir(parents=True,exist_ok=True)
    output=output_dir/OUT.name
    base=(CACHE/'wired/kirin-ubuntu-ram.gz').read_bytes()
    check(digest(base)==records('wired.json')['image_sha256'],'base')
    network=json.loads((DIR/'local.json').read_text())
    ctrl=ipaddress.IPv4Address(network['controller'])
    check(ctrl.is_private and not ctrl.is_loopback, 'controller address')
    public=identity()[1]
    check(re.fullmatch(rb'ssh-ed25519 [a-zA-Z0-9+/=]+', public),'client key')
    files={'etc/kirin/authorized_keys':f'from="{ctrl}" '.encode()+public+b'\n',
           'etc/kirin/controller':str(ctrl).encode(),
           'etc/kirin/ssh-local.conf':(HERE/'ssh-local.conf').read_bytes(),
           'usr/local/sbin/kirin-init':(HERE/'terminal_init.py').read_bytes(),
           'usr/local/sbin/kirin-net':(HERE/'network.py').read_bytes(),
           'usr/local/bin/wifi':(HERE/'wifi.py').read_bytes()}
    for name,expected in vendor.HISI.items():
        basename=name.split('/')[-1]
        data=(DIR/'hisi'/basename).read_bytes()
        check(digest(data)==expected,'UOS Wi-Fi file changed')
        files['opt/kirin-wifi/'+basename]=data
    vendor_hashes=records('hi1105.json')['files']
    check(vendor_hashes==network['files'] and set(vendor_hashes)==set(vendor.NAMES),'vendor inventory')
    extra=Cpio()
    for name in ('vendor','vendor/etc','vendor/firmware','vendor/firmware/hi1105','vendor/firmware/hi1105/pilot'):
        extra.add(name,mode=stat.S_IFDIR|0o755)
    for name,h in vendor_hashes.items():
        data=(DIR/name).read_bytes()
        check(digest(data)==h,name)
        extra.add(name,data,stat.S_IFREG|0o644)
        files[name]=data
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w') as target:
        def put(name,data,link=None):
            info=tarfile.TarInfo(name)
            if link is not None:
                info.type,info.linkname=tarfile.SYMTYPE,link
                target.addfile(info)
            else:
                info.size=len(data)
                executable=name.startswith(('usr/sbin/','usr/local/bin/')) or name=='opt/kirin-wifi/wpa_supplicant'
                info.mode=0o755 if executable else 0o644
                target.addfile(info,io.BytesIO(data))
        for name,data in files.items():
            put(name,data)
        for args in package_files():
            put(*args)
        check({'usr/sbin/iw','usr/sbin/wpa_supplicant','usr/sbin/rfkill'}<=set(target.getnames()),'tools')
    extra.add('network.tar',buf.getvalue(),stat.S_IFREG|0o600)
    old=(HERE/'early.sh').read_bytes()
    injection=b'tar --numeric-owner -xpf /network.tar -C /newroot\n'
    anchor=b'test -x /newroot/sbin/init'
    check(old.count(anchor)==1,'early entry')
    extra.add('network-init',old.replace(anchor,injection+anchor))
    extra.add('TRAILER!!!',mode=0)
    blob=base+gzip.compress(extra.raw,mtime=0)
    check(identity()[0] not in extra.raw and b'-----BEGIN OPENSSH PRIVATE KEY-----' not in extra.raw and b'lab-only' not in extra.raw,'secret or lab file')
    check(not (output_dir/'installed.json').exists() or (output.exists() and digest(output.read_bytes())==digest(blob)),
          'candidate is already deployed; preserve it for rollback')
    dest=output.with_suffix('.part')
    dest.write_bytes(blob)
    dest.replace(output)
    summary={'image_sha256':digest(blob),'size':len(blob),'base_sha256':digest(base),
             'client_public_sha256':digest(public),'overlay_sha256':digest(extra.raw)}
    (output_dir/'built.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    print('Built',len(blob),'bytes, verified vendor files',len(vendor_hashes))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--candidate',action='store_true',help='reconstruct the first home-ready network image')
    modes.add_argument('--wireless',action='store_true',help='new standalone wireless diagnostics candidate')
    if parser.parse_args().wireless:
        wireless_build()
    else:
        build(candidate=True)
