"""Publish the pinned ARM64 tools only in a previously absent Daily user bin directory."""
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile

from lab.build import check
from scripts import collect, inspect_boot, jammy_daily_host as daily, toolkit
from scripts.collect import digest


CHECK = r'''
def kit(cfg):
    main(cfg)
    home=ANCHOR/'.kirin-jammy-home-v1/ubuntu'
    require(home.is_dir() and home.resolve()==home,'home')
    dest=home/'bin'
    tmp=home/'.kirin-tool-stage'
    require(not os.path.lexists(str(tmp)),'unfinished stage')
    if sys.argv[1]=='inspect':
        print('KIRIN-BIN',int(os.path.lexists(str(dest))),int(os.path.lexists(str(home/'.codex'))))
        return
    require(sys.argv[1] in ('publish','verify'),'mode')
    def audit():
        for key,sha in spec['files'].items():
            require(not key.startswith('/') and '..' not in key.split('/'),'path')
            p=dest/key
            st=p.lstat()
            require(p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==1000 and
                    st.st_nlink==1 and st.st_size<320000000 and
                    tool('/usr/bin/sha256sum',str(p)).split()[0]==sha,'tool readback')
    if sys.argv[1]=='publish':
        require(not os.path.lexists(str(dest)),'bin exists')
        fs=os.statvfs(str(home))
        require(fs.f_bavail*fs.f_frsize>10*1024**3 and any(p.read_text().strip()=='1'
                for p in Path('/sys/class/power_supply').glob('*/online')),'space or power')
        import ctypes,hashlib,io,tarfile
        rename=ctypes.CDLL(None).renameat2
        raw=inp.read(197392908)
        require(hashlib.sha256(raw).hexdigest()==PIN,'pin')
        os.umask(0o077)
        tmp.mkdir(mode=0o700)
        def write(key,data,mode):
            require(hashlib.sha256(data).hexdigest()==spec['files'][key],'changed')
            path=tmp/key
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('xb') as f:
                f.write(data)
                f.flush()
                os.fchmod(f.fileno(),mode)
                os.fchown(f.fileno(),1000,1000)
                os.fsync(f.fileno())
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as arc:
            for member in arc:
                if member.isdir():continue
                require(member.isreg() and not member.name.startswith('/') and '..' not in member.name.split('/'),'entry')
                write('kirin-tools-v1/'+member.name,arc.extractfile(member).read(),448 if member.mode&73 else 384)
        for key in ('codex','kcheck'):
            write(key,inp.read(spec[key]),448)
        require(not inp.read(1),'framing')
        for parent,_,_ in os.walk(str(tmp),topdown=False):
            os.chown(parent,1000,1000)
        os.sync()
        require(rename(-100,bytes(tmp),-100,bytes(dest),1)==0,'no replace')
        os.sync()
    audit()
    print('KIRIN-KIT-OK',flush=True)

inp=sys.stdin.buffer
require(inp.readline(32)==b'KIRIN-KIT\n','frame')
spec=json.loads(inp.readline(16384))
kit(spec['layout'])
'''


def program():
    source = daily.system_host.program().split('def verify(')[0]
    source += daily.STATUS.split('main(json.loads')[0]
    source += '\nPIN='+repr(toolkit.CODEX_SHA)+'\n'+CHECK
    compile(source,'tools','exec')
    check(len(shlex.quote(source))<7800,'size')
    return source


def package(raw):
    check(digest(raw)==toolkit.CODEX_SHA, 'pin')
    hashes = {}
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as arc:
        for entry in arc:
            if entry.isdir():
                continue
            name = 'kirin-tools-v1/'+entry.name
            check(entry.isreg() and re.fullmatch(r'[A-Za-z0-9._/-]+',entry.name)
                  and not entry.name.startswith('/') and '..' not in name.split('/') and name not in hashes,
                  'archive entry')
            hashes[name]=digest(arc.extractfile(entry).read())
    extras = {}
    for key, path in (('codex','daily_codex'),('kcheck','daily_kcheck.py')):
        extras[key]=(collect.ROOT/'trial'/path).read_bytes().replace(b'\r\n',b'\n')
        hashes[key]=digest(extras[key])
    return dict(files=hashes,codex=len(extras['codex']),kcheck=len(extras['kcheck'])), b''.join(extras.values())


def transfer(target,secret,mode,meta,data=b''):
    check(mode in ('inspect','publish','verify'),'mode')
    device=json.loads(daily.system_host.MANIFEST.read_text())['device']
    layout={k:device[k] for k in ('disk','parts','anchor','data','swap','size')}
    spec=json.dumps(dict(meta,layout=layout)).encode()
    check(len(spec)<16380,'request')
    env=dict(os.environ,SSH_ASKPASS=(collect.ROOT/'scripts/askpass.sh').as_posix(),
             SSH_ASKPASS_REQUIRE='force',DISPLAY='local:0',KIRIN_ONESHOT=secret)
    remote=inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(program())+' '+mode
    args=[collect.program('ssh',True),*collect.OPTIONS,'-o','PreferredAuthentications=password',
          '-o','ForwardX11=no','-o','ControlPath=none','-T',target,remote]
    result=subprocess.run(args,env=env,input=secret.encode()+b'\nKIRIN-KIT\n'+spec+b'\n'+data,
                          capture_output=True,timeout=450)
    check(result.returncode==0 and b'KIRIN-PROFILE 1' in result.stdout.splitlines(), 'check before retry')
    if mode=='inspect':
        matches,=re.findall(rb'^KIRIN-BIN ([01]) ([01])$',result.stdout,re.M)
        print('bin, Codex home present:',*map(int,matches),flush=True)
        return matches[0]==b'1'
    check(result.stdout.splitlines().count(b'KIRIN-KIT-OK')==1,'readback')
    print('Daily user tools checked',mode,flush=True)


def local_manifest(meta):
    """Read back the updated user commands without authorizing a new publish."""
    files = meta['files'].copy()
    local = (collect.ROOT/'trial/daily_local.py').read_bytes().replace(b'\r\n',b'\n')
    files['.codex-before-local'] = files['codex']
    files['codex'] = files['rg'] = digest(local)
    files['kc'] = digest((collect.ROOT/'trial/daily_kc.py').read_bytes().replace(b'\r\n',b'\n'))
    return dict(meta, files=files)


def run(mode,target,secret):
    check(mode in ('inspect','publish','verify','verify-local'),'mode')
    folder,=[p.parent for p in daily.host.LOGS.glob('*-stock/boot.dpapi')]
    daily.run('verify',folder,target,secret)
    exists=transfer(target,secret,'inspect',{})
    if mode=='inspect':
        return
    check(exists==(mode=='verify'),'unexpected bin directory')
    raw=(toolkit.CACHE/'codex.tgz').read_bytes()
    meta,extra=package(raw)
    if mode=='verify-local':
        return transfer(target,secret,'verify',local_manifest(meta))
    if mode=='publish':
        transfer(target,secret,mode,meta,raw+extra)
    transfer(target,secret,'verify',meta)


if __name__=='__main__':
    run(sys.argv[1],*daily.jammy_disk_check.login())
