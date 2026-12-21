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
