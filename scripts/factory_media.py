"""Portable installer media. All paths come from the pinned project manifests."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.parse
import urllib.request

import zstandard
from scripts import factory_prepare as prep
from trial import factory_boot as boot

check=prep.check
JAMMY='jammy.squashfs'
RAM=boot.build.IMAGE.name
NET=('libnl-3-200','libnl-genl-3-200','libnl-route-3-200','libpcsclite1','wireless-regdb')


def inventory():
    wired=boot.net.records('wired.json')
    specs={JAMMY:prep.kit.MEDIA,RAM:(wired['size'],wired['image_sha256'])}
    packages=boot.net.records('offline-net.json')['manifest']['packages']
    for key in NET:
        rec=packages[key]
        specs[Path(rec['Filename']).name]=(int(rec['Size']),rec['SHA256'])
    check(len(specs)==7,'media inventory')
    return specs


def verify(path,spec):
    size,sha=spec
    check(path.is_file() and path.resolve()==path.absolute() and path.stat().st_size==size,
          'missing or incorrect size: '+path.name)
    with path.open('rb') as src:
        check(hashlib.file_digest(src,'sha256').hexdigest()==sha,'incorrect digest: '+path.name)


def package_rows(data):
    # The five pinned .debs are ar archives containing data.tar.zst. No external tar.
    check(data.startswith(b'!<arch>\n'),'deb signature')
    pos=8
    payload=None
    while pos<len(data):
        header=data[pos:pos+60]
        check(len(header)==60 and header[-2:]==bytes([96,10]),'deb member')
        size=int(header[48:58])
        pos+=60
        check(0<=size<=len(data)-pos,'deb length')
        if header[:16].strip().rstrip(b'/')==b'data.tar.zst':
            check(payload is None,'duplicate payload')
            payload=data[pos:pos+size]
        pos+=size+(size%2)
    check(payload and pos==len(data),'deb content')
    with zstandard.ZstdDecompressor().stream_reader(payload) as reader:
        raw=reader.read(8<<20)
        check(len(raw)<8<<20,'deb size')
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as archive:
        for m in archive:
            path=m.name.removeprefix('./')
            if path.startswith('lib/firmware/'):
                path='usr/'+path
            if not path.startswith(('usr/lib/aarch64-linux-gnu/lib','usr/lib/firmware/regulatory.db')):
                continue
            if m.issym():
                check('/' not in m.linkname and '..' not in m.linkname,'library link')
                yield path,None,m.linkname
            elif m.isfile():
                yield path,archive.extractfile(m).read(),None


def read(folder,notify=lambda name:None):
    rows=[]
    for name,spec in inventory().items():
        notify(name)
        path=folder/name
        verify(path,spec)
        if name.endswith('.deb'):
            data=path.read_bytes()
            check(prep.pkg.digest(data)==spec[1],'network input changed')
            rows.extend(package_rows(data))
    check(len(boot.support_libraries(rows))==6,'wireless dependencies')
    base,busy=boot.bootstrap(folder/RAM)
    return base,busy,rows


def populate(folder,source=None,image=None):
    """Build a clean release directory from an explicit media folder, HTTPS mirror or producer cache."""
    folder=folder.absolute()
    check(folder.resolve()==folder,'media destination')
    folder.mkdir(exist_ok=True,parents=True)
    web=source is not None and source.startswith('https://')
    for name,spec in inventory().items():
        path=folder/name
        print('Verify',name,flush=True)
        if os.path.lexists(path):
            verify(path,spec)
            continue
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            local=Path(tmp)/name
            if web:
                url=source.rstrip('/')+'/'+urllib.parse.quote(name)
                with urllib.request.urlopen(url,timeout=90) as reply, local.open('xb') as out:
                    check(reply.geturl().startswith('https://'),'insecure redirect')
                    remaining=spec[0]
                    while buf:=reply.read(4<<20):
                        remaining-=len(buf)
                        check(remaining>=0,'oversized media')
                        out.write(buf)
            else:
                if source:
                    origin=Path(source)/name
                elif name==JAMMY:
                    check(image is not None,'supply --image or --source')
                    origin=image
                elif name==RAM:
                    origin=boot.build.IMAGE
                else:
                    origin=boot.net.offline_net.CACHE/name
                verify(origin,spec)
                shutil.copyfile(origin,local)
            verify(local,spec)
            os.link(local,path)
    read(folder)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    route=parser.add_mutually_exclusive_group()
    route.add_argument('--source',help='release media directory or HTTPS base URL')
    route.add_argument('--image',type=Path,help='maintainer: Jammy image with verified local build cache')
    args=parser.parse_args()
    populate(args.folder,args.source,args.image)
