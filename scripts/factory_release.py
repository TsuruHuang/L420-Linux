"""Export a clean installer source tree. Never publish, use git history or collect user data."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import zipfile
from scripts import factory_portable as product
from scripts.factory_version import VERSION
from scripts.factory_prepare import pkg, check

ROOT=pkg.ROOT
SCRIPTS="""boot_archive collect factory_client factory_install factory_kit factory_media
factory_portable factory_prepare factory_version factory_wizard inspect_boot kirin_packages
make_portable noble_media offline_net partition_backup partition_plan trial_host vendor_radio
verify_inputs""".split()
TRIAL="""build factory_boot home_build jammy_check_build jammy_daily_build jammy_disk_build
jammy_fix_build jammy_lease_build jammy_login jammy_ram_build jammy_ready_build jammy_retry_build
l420_build network_build partition_ram_build reserve_build split_build system_build wifi_update
workstation_build""".split()
# Keep the portable entry point and its dependencies only. The lab, development SSH
# CLI, original device capture routines and test-only reboot utilities are excluded.
CUTS={
    'lab/build.py':[('def download(', 'class Cpio:'),('def initramfs(',None)],
    'scripts/collect.py':[('def timestamp(',None)],
    'scripts/trial_host.py':[('def require(',None)],
    'scripts/vendor_radio.py':[('def hisi(',None)],
    'scripts/verify_inputs.py':[('CD = ','def require('),('def digest(',None)],
    'scripts/noble_media.py':[('def signed(',None)],
    'scripts/inspect_boot.py':[('def command_runner(', 'EFI = DIRS'),('def pe_info(',None)],
    'scripts/factory_install.py':[(', network_client','\n'),('def stock_command(','def save_stock('),
                                  ('def select_pack(','def differences('),('def paired(',None)],
    'scripts/kirin_packages.py':[('def reference(','def verify_device('),('def audit(','def release('),
                                 ('def save_private(',None)],
    'scripts/offline_net.py':[('def inputs(', 'def verify('),('def stage(',None)],
    'trial/build.py':[('def root(',None)],
    'trial/jammy_daily_build.py':[('from scripts import toolkit','\n'),('@lru_cache(',None)],
    'trial/workstation_build.py':[('from scripts import workstation_stage as stage','\n'),('def payload(',None)],
    'trial/network_build.py':[('def wireless_build(', 'def package_files('),('def build(',None)],
}
PRIVATE=re.compile(rb'(?i)(?:-----BEGIN (?:OPENSSH|RSA|EC|ENCRYPTED)? ?PRIVATE KEY-----|ssh-ed25519 AAAA[A-Za-z0-9+/]{30}|(?:[A-Z]:[\\/](?:Users|Project)[\\/])|(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|10\.\d+)\.\d+\.[1-9]\d*\b|(?:[a-f0-9]{2}:){5}[a-f0-9]{2})')


def export_file(path,out):
    src=ROOT/path
    check(src.resolve()==src and src.is_file(),'unexpected input path')
    text=src.read_text(encoding='utf8')
    for start,end in CUTS.get(path,[]):
        pos=text.index(start)
        text=text[:pos]+(text[text.index(end,pos):] if end else '')
    if path.endswith('.py'):
        compile(text,path,'exec')
    out.parent.mkdir(exist_ok=True,parents=True)
    out.write_text(text.rstrip()+'\n',encoding='utf8',newline='\n')


def check_tree(folder):
    names=[]
    for p in folder.rglob('*'):
        check(p.resolve()==p,'unexpected link')
        if p.is_dir():
            continue
        name=p.relative_to(folder).as_posix()
        check(p.stat().st_size<200000 and p.suffix in
              {'.py','.json','.conf','.md','.txt','.sh','.timer','.rules','.socket','.service',
               '.path','.pkla','.js','.pa',''} and not PRIVATE.search(p.read_bytes()),'review '+name)
        names.append(name)
    return sorted(names)


def sources(out):
    check(out.is_absolute() and out.resolve()==out and out.is_relative_to(ROOT/'references')
          and not out.exists(),'use a fresh directory in references')
    out.mkdir(parents=True)
    product.templates(out)
    for family,names in [('scripts',SCRIPTS),('trial',TRIAL),('lab',['build'])]:
        for n in names:
            name=family+'/'+n+'.py'
            export_file(name,out/name)
    for n in ('scripts/factory-windows.txt','docs/portable-start.txt','tests/test_factory_portable.py',
              'tests/test_factory_release_checks.py'):
        export_file(n,out/n)
    for n in ('README.md','RELEASE.md',product.LICENSE,*product.HELP_FILES,'.gitignore','.gitattributes'):
        # Development docs and installer docs share a single copy of each guide.
        src = 'INSTALL.md' if n == 'README.md' else ('docs/packaging/'+n if n.startswith('.') else n)
        export_file(src,out/n)
    for n in ('lab','trial','scripts','probes','tests'):
        (out/n/'__init__.py').touch(exist_ok=False)
    # Only one source of truth for the media names and digests.
    (out/'MEDIA.json').write_text(json.dumps(product.media.inventory(),sort_keys=True,indent=2)+'\n',
                                 encoding='ascii', newline='\n')
    names=check_tree(out)
    check(VERSION in (out/'RELEASE.md').read_text('utf8'),'release tag')
    print('Reviewed source paths:',len(names))
    return names


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def assemble(out, archive=None, *, version=VERSION, inventory=None):
    if inventory is None:
        inventory = product.media.inventory()
    check(json.loads((out/'repository/MEDIA.json').read_bytes()) ==
          {k: list(v) for k, v in inventory.items()}, 'exported inventory mismatch')
    repo=out/'repository'
    names=check_tree(repo)
    archive=archive or out/'build'/ (product.NAME+'.zip')
    prefix=product.NAME+'/'
    guides=(product.LICENSE,*product.HELP_FILES)
    expected=[product.PROGRAM+'.exe',product.README,*guides]+['media/'+n for n in inventory]
    with zipfile.ZipFile(archive) as z:
        check(sorted(z.namelist())==sorted(prefix+n for n in expected),'offline inventory')
        check(z.testzip() is None,'archive CRC')
        for name in guides:
            check(z.read(prefix+name)==(repo/name).read_bytes(),'guide mismatch '+name)
        check(z.read(prefix+product.README).decode('utf-8-sig').startswith('L420D    '+version),'version')
        for name,(size,sha) in inventory.items():
            with z.open(prefix+'media/'+name) as f:
                check(z.getinfo(f.name).file_size==size and hashlib.file_digest(f,'sha256').hexdigest()==sha,'media')
    assets=out/'assets'
    assets.mkdir()
    full=assets/f'L420-Setup-{version}-win-x64.zip'
    shutil.copyfile(archive,full)
    check(digest(full)==digest(archive) and full.stat().st_size<2**31,'asset size/digest')
    tools=assets/f'L420-Check-{version}.zip'
    tool_files=('probes/factory_readiness.py','trial/factory_health.py',*guides)
    with zipfile.ZipFile(tools,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for name in tool_files:
            check(name in names,'missing check')
            z.write(repo/name,Path(name).name)
    with zipfile.ZipFile(tools) as z:
        check(z.namelist()==[Path(name).name for name in tool_files],'check inventory')
        for name in tool_files:
            check(z.read(Path(name).name)==(repo/name).read_bytes(),'check mismatch '+name)
    sums=''.join(digest(p)+'  '+p.name+'\n' for p in (full,tools))
    (assets/'SHA256SUMS.txt').write_text(sums,encoding='ascii',newline='\n')
    (out/'github-release.md').write_text((repo/'RELEASE.md').read_text('utf8')+
                '\n## SHA-256\n\n'+'~~~text\n'+sums+'~~~\n',encoding='utf8')
    print(sums)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=('sources','assemble'))
    args=p.parse_args()
    folder=ROOT/'references'/('release-'+VERSION)
    if args.mode=='sources':
        sources(folder/'repository')
    else:
        assemble(folder)
