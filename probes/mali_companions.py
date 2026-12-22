"""Read-only UOS collection of fixed graphics software. No home, /etc or disk access."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tarfile

NAMES = """libwayland-client.so.0 libwayland-server.so.0 libwayland-cursor.so.0 libwayland-egl.so.1
libffi.so.6 libffi.so.7 libdrm.so.2 libgbm.so.1 libxshmfence.so.1 libX11-xcb.so.1
libxcb-dri3.so.0 libxcb-present.so.0 libxcb-sync.so.1 libxcb.so.1 libxcb-xfixes.so.0
libX11.so.6 libXau.so.6 libXdmcp.so.6 libbsd.so.0 libEGL.so.1 libGLESv1_CM.so.1 libGLESv2.so.2
libOpenCL.so.1 libGLdispatch.so.0 libglapi.so.0 libEGL_mesa.so.0 libGLX.so.0 libvulkan.so.1
libmali.so.0 libc_secshared.so libudev.so.1 libstdc++.so.6 libgcc_s.so.1""".split()
PIN = '21a8a078d194d4546ac4d48d6a579fa959e702191545961eeb415ebc98bc97da'


def run(*args):
    return sp.check_output(args).decode().strip()


def main():
    if (os.getuid() == 0 or os.uname().release != '5.4.96-arm64-desktop' or
            run('findmnt','-nro','SOURCE','/') != '/dev/sdd3' or
            'ID=uos' not in Path('/etc/os-release').read_text().replace('"','').splitlines()):
        raise SystemExit(1)
    drivers = {}
    for line in run('/sbin/ldconfig','-p').splitlines():
        if ' => ' in line and line.split()[0] in NAMES:
            drivers.setdefault(line.split()[0], Path(line.split(' => ')[-1]))
    for name in NAMES:
        for base in ('/usr/lib/aarch64-linux-gnu','/usr/lib','/lib/aarch64-linux-gnu','/lib'):
            path = Path(base)/name
            if path.is_file():
                drivers.setdefault(name,path)
    drivers['libmali.so.0'] = Path('/usr/lib/aarch64-linux-gnu/libmali.so.0.23.0')
    metadata = {'libraries':{}, 'support':[], 'objects':{}}
    objects = {}

    def add(path, limit):
        if (not path.is_file() or path.stat().st_uid != 0 or path.stat().st_size > limit or
                path.stat().st_mode & 0o022):
            raise ValueError('unexpected factory artifact')
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        objects[sha] = data
        return sha

    for name, p in drivers.items():
        path = p.resolve()
        if not re.fullmatch(r'/(?:usr/)?lib/(?:aarch64-linux-gnu/)?[\w+.-]+(?:/[\w+.-]+)?',str(path)):
            raise ValueError('unexpected driver path')
        sha = add(path,100*1024**2)
        metadata['libraries'][name] = [str(path),sha]
    if metadata['libraries']['libmali.so.0'][1] != PIN:
        raise ValueError('unexpected driver revision')
    for pkg in ('mali-valhall-r23','hw-osal','libwayland-client0','libwayland-server0'):
        for item in run('dpkg-query','-L',pkg).splitlines():
            if not re.fullmatch(r'/usr/(?:include|lib|share)/[a-zA-Z0-9._/+~-]+\.(?:h|xml|json|pc|icd|so(?:\.\d+)*)',item):
                continue
            path = Path(item).resolve()
            if path.is_file() and str(path).startswith(('/usr/lib/','/usr/include/','/usr/share/','/lib/')):
                metadata['support'].append([item,add(path,100*1024**2)])
    metadata['objects'] = {k:len(val) for k,val in objects.items()}
    objects['manifest.json'] = json.dumps(metadata,sort_keys=True).encode()
    if sum(map(len,objects.values())) > 160*1024**2:
        raise SystemExit('inventory size changed')
    with tarfile.open(mode='w|',fileobj=sys.stdout.buffer) as archive:
        for name, val in sorted(objects.items()):
            item = tarfile.TarInfo(name)
            item.size = len(val)
            archive.addfile(item,io.BytesIO(val))


if __name__ == '__main__':
    main()
