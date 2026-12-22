"""Read-only, one-session migration archive for the current Independent layout."""
import getpass
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

from lab.build import check
from scripts import independent_backup as ib, independent_shared
from scripts import partition_backup as archive, inspect_boot
from scripts.partition_stage import BOOTSTRAP

ROOT = ib.ROOT.parent/'migration'
ORDER = (8, 2, 1, 4, 6, 3, 5)
VERSION = 'offline-eight-before-resize-v1'
# Use offline ext4 images for all data volumes. Never collect memory contents from swap.
EXTRA = r"""
import tempfile


def minimum(device):
    _require(device in ('/dev/sdd4','/dev/sdd6','/dev/sdd8'),'slot')
    _require(_run('findmnt','-nro','FSTYPE','-M','/run').strip()==b'tmpfs','RAM workspace')
    fs=os.statvfs('/run')
    _require(fs.f_bavail*fs.f_frsize > 2<<30,'RAM space')
    with tempfile.TemporaryDirectory(dir='/run',prefix='estimate-') as tmp:
        image=Path(tmp)/'metadata'
        _require(not os.path.lexists(image) and image.resolve()==image,'private file')
        _run('e2image','-r',device,str(image),timeout=300)
        _require(image.is_file() and image.stat().st_dev==Path('/run').stat().st_dev
                 and image.stat().st_nlink==1 and not image.is_symlink(),'temporary metadata')
        _run('e2fsck','-fn',str(image),timeout=300)
        return _run('resize2fs','-P',str(image),timeout=600)


def inventory():
    preflight()
    cfg=_maintenance()
    whole={}
    for n in (2,3,4,5,6,8):
        device='/dev/sdd'+str(n)
        with open(device,'rb',buffering=0) as src:
            page=src.read(4096)
        value=str(uuid.UUID(bytes=page[1128:1144]))
        _ext4(page,value,expected['parts'][n-1][1])
        whole[str(n)]=value
        if n!=8:
            _run('e2fsck','-fn',device,timeout=3600)
        if n in (4,6,8):
            msg=minimum(device)
            est=re.search(rb'Estimated minimum size of the filesystem:\s+(\d+)',msg)
            _require(est is not None,'no resize estimate')
            whole['minimum'+str(n)]=int(est.group(1))
    _require(len({whole[str(i)] for i in (2,3,4,5,6,8)})==6,'duplicate identity')
    with open('/dev/sdd7','rb',buffering=0) as src:
        page=src.read(4096)
    _require(struct.unpack_from('<III',page,1024)==(1,4194047,0),'swap geometry')
    shared=json.loads(_run('debugfs','-R','cat /etc/kirin/shared.json','/dev/sdd8'))
    inode=re.search(rb'Inode:\s+(\d+)\s+Type:\s+directory',_run('debugfs','-R','stat /Shared','/dev/sdd5'))
    _require(inode and int(inode[1])>2,'shared directory')
    whole['shared_inode']=int(inode[1])
    _require(shared==dict(expected['shared'],inode=int(inode[1])) and shared['swap']==cfg['swap']
             and shared['data']==cfg['data'],'Shared not enrolled')
    offline()
    session=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    _require(str(uuid.UUID(session))==session,'session')
    meta=json.dumps(dict(identities=whole,session=session)).encode()
    sys.stdout.buffer.write(b'MIGRATION-READY\n'+struct.pack('>I',len(meta))+meta+page)
    sys.stdout.buffer.flush()


inventory()
"""


def enrollment():
    expected, table = ib.enrollment()
    prior, = [p.parent for p in ib.ROOT.glob('backup-*/streams-verified.dpapi')
              if json.loads(archive.unseal(p))['expected']==expected]
    expected['shared'] = independent_shared.enrollment(prior.name)
    return expected,table


def source(expected,collect):
    code = 'expected='+repr(expected)+'\n'+ib.PROBE.read_text('utf8')+'\n'+EXTRA
    if collect:
        s = archive.SENDER
        check(s.count('for n in (5,2,1):')==1 and s.count('if n==5:')==2,'sender changed')
        s = s.replace('for n in (5,2,1):','for n in '+repr(ORDER)+':')
        code += '\ncheck=_require\n'+s.replace('if n==5:','if n in (3,4,5,6,8):')
    code += "\nsys.stdout.buffer.write(b'MIGRATION-END\\n')\n"
    compile(code,'migration-archive','exec')
    return code.encode()


def metadata(folder):
    check(folder.parent==ROOT and folder.resolve()==folder and
          re.fullmatch(r'before-[a-z0-9_]+',folder.name),'private archive')
    record=json.loads(archive.unseal(folder/'verified.dpapi'))
    expected, table=enrollment()
    check(record['format']==VERSION and record['expected']==expected and
          archive.unseal(folder/'gpt.dpapi')==table,'enrollment mismatch')
    page=archive.unseal(folder/'swap-page.dpapi')
    check(len(page)==4096 and page[-10:]==b'SWAPSPACE2' and ib.sha(page)==record['swap_page']
          and uuid.UUID(bytes=page[1036:1052])==uuid.UUID(expected['shared']['swap']),'invalid swap header')
    specs=record['volumes']
    check([s['number'] for s in specs]==list(ORDER),'coverage')
    for s in specs:
        check(s['size']==expected['parts'][s['number']-1][1]*512
              and 0<s['count']<s['size']//archive.CHUNK*2+2
              and len(list(folder.glob(str(s['number'])+'-*.dpapi')))==s['count']
              and re.fullmatch('[a-f0-9]{64}',s['decoded_sha256']),'missing volume')
    return record


def verify_volume(folder, s, identities):
    out=ib.Decoded()
    archive.unpack(folder,s,out)
    n=s['number']
    if n==1:
        return out.finish(1,None)
    check(n in (2,3,4,5,6,8) and out.header[1080:1082]==b'\x53\xef'
          and out.header[1128:1144]==uuid.UUID(identities[str(n)]).bytes
          and int.from_bytes(out.header[1028:1032],'little')*4096==s['size'],'mismatched image')
    return out.digest.hexdigest()


def capture(ssh,cwd,collect):
    check(sys.stdin.isatty() and ROOT.resolve()==ROOT and ROOT.is_relative_to(archive.HERE/'references'),
          'local interactive session')
    expected,table=enrollment()
    code=source(expected,collect)
    if collect:
        check(shutil.disk_usage(ROOT.parent).free > 490<<30,'not enough free space')
        ROOT.mkdir(exist_ok=True)
    cmd=('grep -qw kirin_data_check /proc/cmdline && test -b /dev/sdd8 && '+inspect_boot.SUDO+
         '-- /usr/bin/python3 -ISBu -c '+shlex.quote(BOOTSTRAP)+' '+ib.sha(code)+' '+str(len(code)))
    secret=getpass.getpass('Maintenance backup only (hidden): ')
    with subprocess.Popen([*ssh,cmd],cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(secret.encode()+b'\n'+code)
            del secret
            proc.stdin.close()
            src=proc.stdout
            if src.readline(32)!=b'MIGRATION-READY\n':
                errors=proc.stderr.read(8192)
                print('Authentication rejected' if b'incorrect password' in errors else
                      'Probe stopped at lines: '+str(re.findall(rb'File "kirin-stage", line (\d+)',errors)))
                raise ValueError('offline check failed')
            length=int.from_bytes(archive.read_exact(src,4),'big')
            check(0<length<4096,'metadata length')
            meta=json.loads(archive.read_exact(src,length))
            page=archive.read_exact(src,4096)
            ids=meta['identities']
            check(ids['5']==expected['shared']['data'] and ids['8']==expected['volume']
                  and page[-10:]==b'SWAPSPACE2' and page[1036:1052]==uuid.UUID(expected['shared']['swap']).bytes,
                  'source volumes')
            print('Offline checks passed. Minimum sizes MiB for 4, 6, 8:',
                  [(ids['minimum'+str(n)]+255)//256 for n in (4,6,8)],flush=True)
            if collect:
                folder=Path(tempfile.mkdtemp(dir=ROOT,prefix='before-'))
                archive.seal(folder/'gpt.dpapi',table)
                archive.seal(folder/'swap-page.dpapi',page)
                record=dict(format=VERSION,expected=expected,swap_page=ib.sha(page),volumes=[],**meta)
                archive.seal(folder/'enrollment.dpapi',json.dumps(record).encode())
                for n in ORDER:
                    s=archive.receive(src,folder,n,expected['parts'][n-1][1]*512)
                    record['volumes'].append(s)
                    archive.seal(folder/f'completed-{n}.dpapi',json.dumps(s).encode())
                    print('Received partition',n,'MiB',s['compressed']//(1<<20),flush=True)
            check(src.readline(32)==b'MIGRATION-END\n' and not src.read(1) and proc.wait(timeout=60)==0,
                  'interrupted session, inspect before further work')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if collect:
        for item in record['volumes']:
            item['decoded_sha256']=verify_volume(folder,item,ids)
        archive.seal(folder/'verified.dpapi',json.dumps(record).encode())
        check(metadata(folder)==record,'sealed record')
        print('All seven filesystems, GPT and idle swap header verified.',flush=True)


if __name__=='__main__':
    cfg,_=enrollment()
    source(cfg,False)
    source(cfg,True)
    print('Migration backup ready. Free GiB:',shutil.disk_usage(ROOT.parent).free>>30)
