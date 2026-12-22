"""UOS inventory and one-time, explicitly scoped retirement of 11 inactive files."""
import json
import re
import shlex

from lab.build import check
from scripts import jammy_disk_inspect as disk, inspect_boot, system_host, jammy_daily_host as daily
from scripts import volume_inspect

OLD24 = {key+'.before-recovery-%02d'%n:key for n in range(1,5) for key in ('system','home')}
OLD22 = {name:'jammy' for name in ('desktop.before-recovery-01','desktop.img','desktop.recovered-02')}
OLD = {**OLD24, **OLD22}
LIVE = {'system.img':'system','home.img':'home'}

BASE = r'''
def guard(cfg):
    require(inspect()==cfg['layout'],'layout')
    require(Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','data errors')
    require(tool('/usr/bin/sha256sum','/boot/grub/custom.cfg').split()[0]==cfg['menu'],'menu')
    require(not os.statvfs(str(DATA)).f_flag & os.ST_RDONLY,'data read only')
    for d in (FOLDER,ANCHOR/'.kirin-jammy-v1',ANCHOR/'.kirin-jammy-ram',ANCHOR/'.kirin-jammy-home-v1'):
        st=d.lstat()
        require(d.resolve()==d and stat.S_ISDIR(st.st_mode) and st.st_uid==st.st_gid==0 and
                stat.S_IMODE(st.st_mode)==0o700 and st.st_dev==DATA.stat().st_dev,'folder')

def checked(cfg,name,kind):
    path=(ANCHOR/'.kirin-jammy-v1' if kind=='jammy' else FOLDER)/name
    st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid==st.st_gid==0 and st.st_nlink==1
            and stat.S_IMODE(st.st_mode)==0o600 and st.st_dev==DATA.stat().st_dev
            and st.st_size==((16 if kind=='home' else 32)<<30) and fsid(path)==cfg[kind]
            and not tool('/sbin/losetup','-j',str(path)),'file')
    return path,st

def stamp(st):
    return [st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_blocks]
'''

REPORT = r'''
import errno
def report(cfg):
    guard(cfg)
    fs=os.statvfs(str(DATA))
    print('DATA',fs.f_blocks*fs.f_frsize,fs.f_bavail*fs.f_frsize)
    for name,kind in cfg['items'].items():
        try:
            p,st=checked(cfg,name,kind)
        except FileNotFoundError:
            print('MISSING',name)
            continue
        pos=total=0
        with p.open('rb') as f:
            while pos<st.st_size:
                try:
                    first=os.lseek(f.fileno(),pos,os.SEEK_DATA)
                except OSError as e:
                    if e.errno==errno.ENXIO:break
                    raise
                pos=os.lseek(f.fileno(),first,os.SEEK_HOLE)
                require(first<pos<=st.st_size,'extent')
                total+=pos-first
        print('DISK',name,st.st_size,st.st_blocks*512,total)
        print('STAMP',name,*stamp(st))
    for d in (FOLDER,ANCHOR/'.kirin-jammy-v1',ANCHOR/'.kirin-jammy-ram',ANCHOR/'.kirin-jammy-home-v1'):
        print('PROJECT',d.name,tool('/usr/bin/du','-sx','-B1',str(d)).split()[0])
report(json.loads(sys.argv[1]))
'''

RETIRE = r'''
cfg=json.loads(sys.argv[1])
guard(cfg)
require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'power')
old={key+'.before-recovery-%02d'%n:key for n in range(1,5) for key in ('system','home')}
old.update({name:'jammy' for name in ('desktop.before-recovery-01','desktop.img','desktop.recovered-02')})
live={'system.img':'system','home.img':'home'}
before=cfg['before']
require(set(before)==set(old)|set(live) and len({tuple(v[:2]) for v in before.values()})==13,'exact set')
def validate(name,kind):
    path,st=checked(cfg,name,kind)
    require(stamp(st)==before[name],'identity changed')
    return path
for name,kind in {**old,**live}.items():
    validate(name,kind)
require(sum(before[k][2] for k in old)==288<<30,'size')
targets={tuple(before[k][:2]) for k in old}
for proc in Path('/proc').glob('[0-9]*'):
    try:
        for fd in (proc/'fd').iterdir():
            try:
                st=fd.stat()
                require((st.st_dev,st.st_ino) not in targets,'open')
            except FileNotFoundError:pass
    except FileNotFoundError:pass
for name,kind in old.items():
    path=validate(name,kind)
    fd=os.open(str(path.parent),os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
    try:
        require(stamp(os.stat(name,dir_fd=fd,follow_symlinks=False))==before[name],'changed')
        os.unlink(name,dir_fd=fd)
        os.fsync(fd)
        print('RETIRED',name,flush=True)
    finally:os.close(fd)
for name,kind in live.items():
    validate(name,kind)
guard(cfg)
'''


def config():
    dev=json.loads(system_host.MANIFEST.read_text())['device']
    evidence=json.loads((daily.host.BASE/'evidence/jammy-daily.json').read_text())
    return dict(layout=disk.layout(),system=dev['system'],home=dev['home'],
                jammy=disk.deploy.blank()[0]['volume'],menu=evidence['menu']['sha256'])


def source():
    return system_host.program().split('def verify(')[0]+BASE


def remote(body,cfg):
    program=source()+body
    compile(program,'storage','exec')
    req=inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(program)+' '+shlex.quote(json.dumps(cfg))
    check(len(req)<8050,'request size')
    return req


def inventory(run,*,private=False):
    items={**OLD,**LIVE}
    raw=run(remote(REPORT,dict(config(),items=items)))
    total,free=next(iter(re.findall(rb'^DATA (\d+) (\d+)$',raw,re.M)))
    files={name.decode():[int(x) for x in sizes] for name,*sizes in re.findall(
        rb'^DISK ([a-z0-9.-]+) (\d+) (\d+) (\d+)$',raw,re.M)}
    missing=[s.decode() for s in re.findall(rb'^MISSING ([a-z0-9.-]+)$',raw,re.M)]
    check(set(files)|set(missing)==set(items) and set(LIVE)<=files.keys(),'incomplete inventory')
    groups={name.decode():int(n) for name,n in re.findall(rb'^PROJECT ([a-z0-9.-]+) (\d+)$',raw,re.M)}
    check(len(groups)==4,'project sizes')
    print('Data GiB, available GiB',round(int(total)/2**30,3),round(int(free)/2**30,3))
    for name,values in files.items():
        print(name,*[round(n/2**30,3) for n in values])
    print('Absent',missing)
    print('Directories GiB',{k:round(v/2**30,3) for k,v in groups.items()})
    print('Retired GiB',round(sum(v[1] for k,v in files.items() if k in OLD)/2**30,3),flush=True)
    result=dict(total=int(total),free=int(free),files=files,missing=missing,groups=groups)
    if private:
        stamps={r[1].decode():list(map(int,r[2:])) for r in map(bytes.split,raw.splitlines())
                if len(r)==8 and r[0]==b'STAMP'}
        check(stamps.keys()==files.keys(),'metadata')
        return result,stamps
    return result


def plan(before,stamps):
    check(not before['missing'] and set(stamps)==set(OLD)|set(LIVE) and
          len({tuple(v[:2]) for v in stamps.values()})==13,'incomplete or duplicate')
    check(sum(stamps[k][2] for k in OLD)==288<<30,'retired total')
    return remote(RETIRE,dict(config(),before=stamps))


def current(run):
    check(daily.profile(run),'Daily profile')
    def inspect(req):
        raw=run(req)
        check({b'KIRIN-STATUS '+k+b' 1 0 0 1 0' for k in (b'home',b'system')}<=set(raw.splitlines())
              and b'KIRIN-DATA 0 0 1' in raw.splitlines(),'live volumes')
        return raw
    volume_inspect.inspect(inspect)


def retire_once(run,folder,target,secret):
    daily.run('verify',folder,target,secret)
    current(run)
    before,stamps=inventory(run,private=True)
    request=plan(before,stamps)
    old=json.loads((disk.deploy.CACHE/'retire-11-requested.json').read_text())
    check(before['files']==old['files'],'initial inventory changed')
    marker=disk.deploy.CACHE/'retire-11-checked.json'
    with marker.open('x') as f:
        json.dump(before,f)
    raw=run(request)
    check(re.findall(rb'^RETIRED ([a-z0-9.-]+)$',raw,re.M)==[k.encode() for k in OLD],'inspect before retry')
    after,remaining=inventory(run,private=True)
    check(set(after['missing'])==set(OLD) and remaining=={k:stamps[k] for k in LIVE},'postcondition')
    print('Available increase GiB',round((after['free']-before['free'])/2**30,3),flush=True)
    current(run)
    daily.run('verify',folder,target,secret)
    with (disk.deploy.CACHE/'retire-11-verified.json').open('x') as f:
        json.dump(after,f)


if __name__=='__main__':
    inventory(inspect_boot.command_runner(*disk.deploy.audit.login(),timeout=300))
