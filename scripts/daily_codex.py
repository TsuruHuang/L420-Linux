"""Check only the pinned tool executables, never credentials or project contents."""
import os
import re
import subprocess

from lab.build import check
from scripts import daily_storage as disk, jammy_daily_tools as tools
from scripts.collect import ROOT,digest


COMPARE = r'''
import hashlib
cfg=json.loads(sys.argv[1])
guard(cfg)
image,st=checked(cfg,'home.img','home')
for part in ('bin/codex','codex-path/rg'):
    name='kirin-tools-v1/'+part
    live=ANCHOR/'.kirin-jammy-home-v1/ubuntu/bin'/name
    info=live.lstat()
    require(live.resolve()==live and stat.S_ISREG(info.st_mode) and info.st_nlink==1
            and info.st_uid==info.st_gid==1000 and info.st_size<=310000000,'Daily exe')
    sha=tool('/usr/bin/sha256sum',str(live)).split()[0]
    require(sha==cfg['pins'][part],'Daily fingerprint')
    query=['/sbin/debugfs','-R','cat /'+name,str(image)]
    with subprocess.Popen(query,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        count=0
        h=hashlib.sha256()
        for chunk in iter(lambda:proc.stdout.read(1048576),b''):
            count+=len(chunk)
            require(count<=310000000,'legacy size')
            h.update(chunk)
        require(proc.wait(timeout=10)==0,'legacy read')
    print('COMPARED',part,info.st_size,count,int(h.hexdigest()==sha))
require(stamp(image.lstat())==stamp(st),'home changed')
'''


def pins():
    meta,_=tools.package((tools.toolkit.CACHE/'codex.tgz').read_bytes())
    return {p:meta['files']['kirin-tools-v1/'+p] for p in ('bin/codex','codex-path/rg')}


def compare(run):
    check(disk.daily.profile(run),'Daily')
    raw=run(disk.remote(COMPARE,dict(disk.config(),pins=pins())))
    rows=re.findall(rb'^COMPARED (bin/codex|codex-path/rg) (\d+) (\d+) ([01])$',raw,re.M)
    check(len(rows)==2,'missing comparison')
    for part,current,old,same in rows:
        print(part.decode(),'Daily, legacy bytes, SHA256 equal',int(current),int(old),int(same))
    return all(a==b and same==b'1' for _,a,b,same in rows)


ADD=r'''
import hashlib
cfg=json.loads(sys.argv[1])
guard(cfg)
private=ANCHOR/'.kirin-jammy-home-v1'
home=private/'ubuntu'
folder=home/'bin'
for p in (home,folder):
    s=p.lstat()
    require(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==1000
            and stat.S_IMODE(s.st_mode)==0o700 and s.st_dev==private.stat().st_dev,'user dir')
stage=private/'.kc-stage'
dest=folder/'kc'
require(not os.path.lexists(str(stage)),'unfinished')
if cfg['add']:
    require(not os.path.lexists(str(dest)),'already present')
    require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'power')
    raw=sys.stdin.buffer.read(16000)
    require(len(raw)==cfg['length'] and hashlib.sha256(raw).hexdigest()==cfg['sha'],'input')
    os.umask(0o077)
    with stage.open('xb') as f:
        f.write(raw)
        f.flush()
        os.fchown(f.fileno(),1000,1000)
        os.fchmod(f.fileno(),0o700)
        os.fsync(f.fileno())
    os.link(str(stage),str(dest),follow_symlinks=False)
    stage.unlink()
    for d in (folder,private):
        fd=os.open(str(d),os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
s=dest.lstat()
require(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==1000 and s.st_nlink==1
        and stat.S_IMODE(s.st_mode)==0o700 and s.st_size==cfg['length'] and dest.resolve()==dest
        and hashlib.sha256(dest.read_bytes()).hexdigest()==cfg['sha'],'readback')
print('KC-VERIFIED')
'''


def launcher():
    raw=(ROOT/'trial/daily_kc.py').read_bytes().replace(b'\r\n',b'\n')
    compile(raw,'kc','exec')
    check(len(raw)<16000,'size')
    return raw


def request(add,raw):
    return disk.remote(ADD,dict(disk.config(),add=add,sha=digest(raw),length=len(raw)))


def publish(run,target,secret,expected):
    raw=launcher()
    check(digest(raw)==expected,'tested version')
    tools.run('verify',target,secret)
    check(compare(run),'legacy comparison')
    env=dict(os.environ,SSH_ASKPASS=(ROOT/'scripts/askpass.sh').as_posix(),
             SSH_ASKPASS_REQUIRE='force',DISPLAY='local:0',KIRIN_ONESHOT=secret)
    args=[tools.collect.program('ssh',True),*tools.collect.OPTIONS,'-o','PreferredAuthentications=password',
          '-o','ForwardX11=no','-o','ControlPath=none','-T',target,request(True,raw)]
    result=subprocess.run(args,input=secret.encode()+b'\n'+raw,env=env,capture_output=True,timeout=120)
    check(result.returncode==0 and b'KC-VERIFIED' in result.stdout.splitlines(),'inspect before retry')
    check(b'KC-VERIFIED' in run(request(False,raw)).splitlines(),'second readback')
    print('Daily kc verified',digest(raw),flush=True)
