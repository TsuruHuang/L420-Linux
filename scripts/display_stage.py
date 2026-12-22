"""Windows-only staging of signed Ubuntu ARM64 packages for the isolated display lab."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import json
import subprocess
import tempfile

from scripts import offline_net as net

CACHE=net.v.REF/'display-lab'
# Files for an X11 software-rendering smoke test. No Mesa acceleration or package installation.
PACKAGES="""xserver-xorg-core xserver-xorg-video-fbdev xserver-xorg-video-dummy
xserver-xorg-input-libinput xserver-common libx11-6 libx11-data xkb-data x11-xkb-utils
libxkbfile1 libxext6 libxrender1 libxrandr2 libxfixes3 libxt6t64 libice6 libsm6 libxmu6
libxaw7 libxpm4 libxau6 libxdmcp6 libxcb1 libxfont2 libfontenc1 libfreetype6 libpng16-16t64
libbrotli1 libdrm2 libdrm-common libpixman-1-0 libepoxy0 libegl1 libgbm1 libgl1 libglx0
libglvnd0 libpciaccess0 libunwind8 libxcvt0 libxshmfence1 libwayland-server0 libinput10
libinput-bin libevdev2 libmtdev1t64 libwacom9 libwacom-common libgudev-1.0-0 libxi6
libxinerama1 xauth libxmuu1 libbsd0 libmd0 libexpat1 libglib2.0-0t64 x11-common""".split()


def stage(fetch=False):
    records=net.inputs(PACKAGES)
    CACHE.mkdir(exist_ok=True)
    def get(name):
        item=records[name]
        path=CACHE/Path(item['Filename']).name
        if fetch and not path.exists():
            with tempfile.TemporaryDirectory(dir=CACHE) as td:
                tmp=Path(td)/path.name
                subprocess.run(['curl.exe','-q','-fsSL','--proto','=https','--proto-redir','=https',
                                '--connect-timeout','10','--retry','2','--max-time','60',
                                '-o',str(tmp),net.URL+item['Filename']],check=True,timeout=210)
                net.verify(tmp,item)
                tmp.replace(path)
        net.verify(path,item)
        return int(item['Size'])
    with ThreadPoolExecutor(max_workers=5) as pool:
        total=sum(pool.map(get,records))
    print(len(records),'verified packages, bytes',total,flush=True)
    (CACHE/'manifest.json').write_text(json.dumps(records,sort_keys=True,indent=2)+'\n')
    return records


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch',action='store_true')
    stage(parser.parse_args().fetch)
