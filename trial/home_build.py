"""A small additional archive, loaded with the verified Network image for persistent home."""
import gzip
import io
import json
import stat
import tarfile
from lab.build import Cpio, check
from trial import network_build as net
from scripts.collect import digest

HERE = net.HERE
CACHE = net.DIR/'home'
FLAGS = net.FLAGS.replace('rdinit=/network-init','kirin_home rdinit=/home-init')
PARTS = [[2048,614400],[616448,3145728],[3762176,52428800],[56190976,52428800],
         [108619776,815519744],[924139520,39845888],[963985408,33552384]]
SIZE = 16*1024**3


def base():
    data=(net.CANDIDATE/net.OUT.name).read_bytes()
    check(digest(data)==net.records('network.json')['network2']['image']['sha256'],'Network image changed')
    return data


def addon(spec):
    files = {'etc/kirin/home.json':json.dumps(spec).encode(),
             'usr/local/sbin/kirin-home':(HERE/'home_volume.py').read_bytes(),
             'usr/local/sbin/kirin-init':(HERE/'terminal_init.py').read_bytes(),
             'usr/local/bin/kirin-console':(HERE/'console.sh').read_bytes()}
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w') as target:
        for name,data in files.items():
            entry=tarfile.TarInfo(name)
            entry.size=len(data)
            entry.mode=0o600 if name.startswith('etc/') else 0o644
            target.addfile(entry,io.BytesIO(data))
    c=Cpio()
    c.add('home.tar',buf.getvalue(),stat.S_IFREG|0o600)
    early=(HERE/'early.sh').read_bytes()
    anchor=b'test -x /newroot/sbin/init'
    check(early.count(anchor)==1,'unpack hook')
    c.add('home-init',early.replace(anchor,b'tar --numeric-owner -xpf /network.tar -C /newroot\n'
                                    b'tar --numeric-owner -xpf /home.tar -C /newroot\n'+anchor))
    c.add('TRAILER!!!',mode=0)
    return gzip.compress(bytes(c.raw),mtime=0)
