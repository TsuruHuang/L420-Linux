"""Prepare a small signed Jammy ARM64 app set on Windows. No hardware access."""
import json
import hashlib
import getpass
import lzma
import re
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from lab.build import check
from scripts import jammy_archive as archive

FOLDER = archive.CACHE/'independent-apps-v1'
PACKAGES = {
    'sqlite3': ('jammy-updates','main','3.37.2-2ubuntu0.10'),
    'gtk-3-examples': ('jammy-updates','main','3.24.33-1ubuntu2.2'),
    'geany': ('jammy','universe','1.38-1'),
    'geany-common': ('jammy','universe','1.38-1'),
    'drawing': ('jammy','universe','0.8.5-2'),
    'gnome-clocks': ('jammy','universe','41.0-2'),
}


def resolve():
    result={}
    for suite,component in sorted({v[:2] for v in PACKAGES.values()}):
        path=archive.index(suite,component,archive.release(suite))[2]
        for p in archive.verify.packages(lzma.decompress(path.read_bytes()).decode()):
            name=p['Package']
            if name not in PACKAGES or PACKAGES[name]!=(suite,component,p['Version']):
                continue
            rel=p['Filename']
            check(name not in result and p['Architecture'] in ('arm64','all') and
                  re.fullmatch(r'pool/'+component+r'/[a-z0-9+.-]+/[a-z0-9+.-]+/[-a-zA-Z0-9_.+~]+\.deb',rel)
                  and '..' not in rel and rel.endswith('/'+name+'_'+p['Version']+'_'+p['Architecture']+'.deb')
                  and re.fullmatch('[a-f0-9]{64}',p['SHA256']) and 0<int(p['Size'])<8<<20, 'package metadata')
            result[name]=dict(component=component,suite=suite,version=p['Version'],architecture=p['Architecture'],
                              file=rel,size=int(p['Size']),sha256=p['SHA256'])
    check(set(result)==set(PACKAGES),'missing app in signed index')
    return result


def fetch(item):
    name,spec=item
    urls=[url+spec['file'] for url in archive.MIRRORS]
    archive.fetch(FOLDER/(name+'.deb'),urls,spec['size'],spec['sha256'])
    print(name,spec['version'],spec['component'],spec['size'],flush=True)


def prepare():
    plan=resolve()
    FOLDER.mkdir(exist_ok=True)
    check(FOLDER.resolve()==FOLDER,'cache path')
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(fetch,plan.items()))
    manifest=FOLDER/'packages.json'
    if not manifest.exists():
        with manifest.open('x',encoding='utf8') as output:
            json.dump(plan,output,sort_keys=True)
    check(json.loads(manifest.read_text())==plan,'snapshot changed')
    return plan


def send(ssh,cwd,mode):
    from scripts import partition_stage as stage, inspect_boot
    check(mode in ('plan','install','remove-demo'),'operation')
    plan=prepare()
    code=(stage.ROOT/'partition_apps.py').read_bytes()+b'\nrun('+repr(plan).encode()+b','+repr(mode).encode()+b')\n'
    compile(code,'apps','exec')
    payload=b'' if mode=='remove-demo' else b''.join((FOLDER/(n+'.deb')).read_bytes() for n in sorted(plan))
    prefix='grep -qw kirin_partition /proc/cmdline && '
    if mode!='plan':
        check(sys.stdin.isatty(),'interactive terminal required')
        prefix+=inspect_boot.SUDO+'-- '
    remote=(prefix+'/usr/bin/python3 -ISBu -c '+shlex.quote(stage.BOOTSTRAP)+' '+
            hashlib.sha256(code).hexdigest()+' '+str(len(code)))
    auth=b'' if mode=='plan' else getpass.getpass('Independent sudo (hidden): ').encode()+b'\n'
    result=subprocess.run([*ssh,remote],cwd=cwd,input=auth+code+payload)
    del auth
    check(result.returncode==0,'check remote state before any further action')


if __name__=='__main__':
    prepare()
