"""Windows downloads only. Lock the offline apt simulation to signed Noble ARM64 indexes."""
from concurrent.futures import ThreadPoolExecutor
import json
import lzma
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile
from scripts import desktop_stage as ds, gnome_stage, gui_stage
from scripts.collect import digest
from trial import panel_build

REF = ds.v.REF
CACHE = REF/'workstation'
POOL = CACHE/'pool'
PLAN = gui_stage.WORK/'apt-394854913d23.txt'
REJECT = {'network-manager', 'wpasupplicant', 'gdm3', 'grub-common', 'initramfs-tools', 'snapd', 'udisks2'}
EXTRA = ['tree','htop','jq','unzip','zip','libjq1','libonig5','libnl-genl-3-200','libnl-3-200']
EXTRA += """libexempi8 libexif12 libhandy-1-0 libpeas-common libpython3.12t64 libpeas-1.0-0
gir1.2-gtk-3.0 gir1.2-peas-1.0 librsvg2-common webp-pixbuf-loader eog gjs gnome-characters gnome-clocks""".split()


def indexes():
    evidence = json.loads((REF.parent/'evidence/inputs.json').read_text())
    for suite, universe in ds.UNIVERSE.items():
        ds.v.check_signature(ds.v.ARCHIVE, 'ubuntu-archive-keyring.gpg', suite+'.release')
        release = (REF/(suite+'.release')).read_text().splitlines()
        for section in ('main','universe'):
            source = (REF/(suite+'.xz') if section == 'main' else
                      ds.CACHE/('universe'+suite[5:]+'.xz'))
            raw = source.read_bytes()
            sha = evidence[suite]['index_sha256'] if section == 'main' else universe
            row = [sha,str(len(raw)),section+'/binary-arm64/Packages.xz']
            ds.v.require('Suite: '+suite in release and digest(raw)==sha and
                         any(l.split()==row for l in release), 'signed index mismatch')
            yield from ds.v.packages(lzma.decompress(raw).decode())


def select(plan):
    pairs = re.findall(r'^Inst ([a-z0-9.+-]+) \(([^ ]+) localhost \[(?:arm64|all)\]\)(?: \[\])?$',plan,re.M)
    selected = dict(pairs)
    ds.v.require('0 upgraded, 380 newly installed, 0 to remove' in plan and
                 len(pairs)==len(selected)==plan.count('\nInst ')==380 and
                 not REJECT.intersection(selected) and
                 not any(s.startswith(('linux-', 'grub-', 'shim-')) for s in selected), 'apt plan changed')
    return selected


def records():
    chosen = select(PLAN.read_text())
    items = {}
    for p in indexes():
        name = p['Package']
        if name not in EXTRA and chosen.get(name)!=p['Version']:
            continue
        ds.v.require(p['Architecture'] in ('arm64','all') and '..' not in p['Filename'] and
                     re.fullmatch(r'pool/(main|universe)/[-A-Za-z0-9_./+~]+\.deb',p['Filename']), 'package path')
        items[name] = {k:p[k] for k in ('Version','Filename','SHA256','Size','Installed-Size','Architecture')}
    ds.v.require(set(items)==set(chosen)|set(EXTRA),'missing '+str((set(chosen)|set(EXTRA))-set(items)))
    return dict(sorted(items.items()))


def get(item):
    name, rec = item
    target = POOL/(name+'.deb')
    if not target.exists():
        for directory in (ds.CACHE,gnome_stage.CACHE,gui_stage.CACHE,panel_build.stage.CACHE,ds.net.CACHE):
            src = directory/Path(rec['Filename']).name
            if src.is_file() and digest(src.read_bytes()) == rec['SHA256']:
                shutil.copyfile(src,target)
                break
    if not target.exists():
        for base in (ds.net.URL,'https://mirrors.tuna.tsinghua.edu.cn/ubuntu-ports/'):
            with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
                file = Path(tmp)/'pkg.deb'
                result = sp.run(['curl.exe','-q','-fsSL','--proto','=https','--proto-redir','=https',
                                 '--connect-timeout','12','--max-time','180','-o',file,base+rec['Filename']])
                if not result.returncode and digest(file.read_bytes())==rec['SHA256']:
                    file.replace(target)
                    break
    if not target.exists():
        print('missing', name, flush=True)
        return name
    ds.net.verify(target,rec)


def stage():
    POOL.mkdir(exist_ok=True,parents=True)
    items = records()
    print(len(items),sum(int(p['Size']) for p in items.values()),'bytes',
          sum(int(p['Installed-Size']) for p in items.values()),'KiB installed',flush=True)
    with ThreadPoolExecutor(6) as pool:
        missing = list(filter(bool,pool.map(get,items.items())))
    ds.v.require(not missing, 'missing '+str(missing))
    (CACHE/'packages.json').write_text(json.dumps(items,indent=2,sort_keys=True))
    print('verified',len(items))


if __name__=='__main__':
    stage()
