"""Produce an offline Windows test kit from an empty output directory. No upload."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from scripts import factory_media as media
from scripts.factory_kit import SHARING
from scripts.factory_prepare import check, pkg

TEMPLATES="""scripts/partition_plan.py probes/partition-offline.py probes/factory_readiness.py
trial/ssh-local.conf trial/panel_kms.conf trial/partition_wifi.py trial/nearby.py
trial/jammy_lease.py trial/partition_ssh.sh trial/early.sh trial/home_volume.py trial/jammy_ram.py
trial/network.py trial/desk_debug.py trial/l420_setup.py trial/l420_wifi.py trial/jammy_stats.py
trial/jammy_radio.py trial/jammy_ready.py trial/jammy_retry.py trial/l420_boot.py trial/jammy_disk.py
trial/jammy_daily.py trial/split_apply.py trial/split_check.py trial/split_table.py trial/partition_boot.py
trial/factory_storage.py trial/factory_offline.py trial/factory_health.py trial/factory_session.py trial/factory_uos.py""".split()
INDEPENDENT="""kirin-speakers.path kirin-speakers.service kirin-bluetooth.timer kirin-bluetooth.service
kirin-clock.path kirin-clock.service kirin-clock.timer kirin-online.path kirin-online.service
amp.py clock_sync.py online.py default.pa kdual 99-z-kirin-usb.rules mount_options.conf 99-kirin-usb.pkla
wifi_panel.py kirin-wifi@l420.local/extension.js kirin-wifi@l420.local/metadata.json factory_profile.py""".split()
INDEPENDENT += [name for _,name in SHARING.values()]
NAME='L420-Ubuntu-22.04'
PROGRAM='L420-Setup'
README='使用说明.txt'
HELP_FILES=('TROUBLESHOOTING.md','AI-HELP.md','AI-REPORT.txt')
LICENSE='LICENSE'


def help_files(folder):
    base=pkg.ROOT/'docs/distribution'
    if not base.is_dir():
        base=pkg.ROOT  # The public repository keeps the guides next to README.
    paths=[]
    for name in HELP_FILES:
        source=base/name
        check(source.resolve()==source and source.is_file(),'missing guide '+name)
        body=source.read_text(encoding='utf8').rstrip()
        check(body,'empty guide '+name)
        path=folder/name
        with path.open('x',encoding='utf8',newline='\n') as f:
            f.write(body+'\n')
        paths.append(path)
    return paths


def license_file(folder):
    source=pkg.ROOT/'docs/distribution'/LICENSE
    if not source.is_file():
        source=pkg.ROOT/LICENSE
    dest=folder/LICENSE
    check(source.resolve()==source and source.is_file(),'missing release license')
    with dest.open('x',encoding='utf8',newline='\n') as out:
        out.write(source.read_text(encoding='utf8').rstrip()+'\n')
    return dest


def templates(work):
    for name in TEMPLATES+['trial/independent/'+n for n in INDEPENDENT]:
        dest=work/name
        dest.parent.mkdir(exist_ok=True,parents=True)
        dest.write_bytes((pkg.ROOT/name).read_bytes().replace(b'\r\n',b'\n'))
    (work/'evidence').mkdir()
    for name,keys in [('boot',['verified_files']),('factory-drivers',[]),('wired',['size','image_sha256']),
                      ('offline-net',['manifest']),('kirin-packages',['package_sha256'])]:
        source=media.boot.net.records(name+'.json')
        data={k:source[k] for k in keys} if keys else source
        (work/'evidence'/(name+'.json')).write_text(json.dumps(data,sort_keys=True),encoding='ascii')


def compile_app(dest):
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        work=Path(temp)
        resources=work/'data'
        templates(resources)
        args=[sys.executable,'-m','PyInstaller','--onefile','--windowed','--noupx',
              '--name',PROGRAM,'--distpath',str(work/'dist'),'--workpath',str(work/'build'),
              '--specpath',str(work),'--paths',str(pkg.ROOT),'--log-level','WARN',
              '--add-data',str(resources)+':.','--exclude-module','scripts.jammy_daily_archive',
              '--exclude-module','scripts.kirin_update','--exclude-module','unittest',
              str(pkg.ROOT/'scripts/factory_wizard.py')]
        subprocess.run(args,cwd=pkg.ROOT,check=True)
        with (work/'dist'/(PROGRAM+'.exe')).open('rb') as source,dest.open('xb') as handle:
            shutil.copyfileobj(source,handle,4<<20)


def release(folder,source,image):
    check(folder.resolve()==folder and folder.is_relative_to(pkg.ROOT/'references') and
          folder.name==NAME,'use a new folder under references')
    folder.mkdir(exist_ok=True,parents=True)
    media.populate(folder/'media',source,image)
    exe=folder/(PROGRAM+'.exe')
    compile_app(exe)
    notes=(pkg.ROOT/'docs/portable-start.txt').read_text(encoding='utf8')
    with (folder/README).open('x',encoding='utf-8-sig') as doc:
        doc.write(notes)
    # Never zip the whole working directory. A previous run could contain private files.
    paths=[exe,folder/README,license_file(folder)]+help_files(folder)+[folder/'media'/name for name in media.inventory()]
    archive=folder.parent/(folder.name+'.zip')
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_STORED) as out:
        for path in paths:
            check(path.resolve()==path,'untrusted output path')
            out.write(path,path.relative_to(folder.parent).as_posix())
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        with zipfile.ZipFile(archive) as z:
            check(sorted(z.namelist())==sorted(p.relative_to(folder.parent).as_posix() for p in paths),'kit')
            z.extractall(tmp)
        isolated=Path(tmp)/NAME/exe.name
        subprocess.run([isolated,'--self-check'],cwd=tmp,check=True,timeout=150)
    with archive.open('rb') as src:
        digest=hashlib.file_digest(src,'sha256').hexdigest()
    print('Verified standalone kit',archive.name,archive.stat().st_size,digest)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--source',help='directory or HTTPS URL of the seven media files')
    group.add_argument('--image',type=Path,help='maintainer Jammy image')
    args=parser.parse_args()
    release(args.output.absolute()/NAME,args.source,args.image)
