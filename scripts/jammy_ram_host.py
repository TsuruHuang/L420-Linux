"""Stage one signed-source-derived RAM preview and append one menu item. No reboot command."""
from functools import lru_cache
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

from lab.build import check, LAB
from scripts import collect, inspect_boot, jammy_ram_plan as plan, trial_host as host
from trial.system_build import replace


@lru_cache(maxsize=1)
def prepare(folder):
    info, archive, menu, proof = plan.candidate(folder)
    record = json.loads((LAB.parent/'evidence/jammy-ram.json').read_text())
    check(proof == record['preview_sha256'] and record['vm']['panel_pass']
          and record['vm']['rejections'] == ['geometry','swap','anchor','digest']
          and record['vm']['unchanged'] and record['plan']['menu_bytes']==len(menu)
          and record['plan']['addon_bytes']==len(archive),'simulation mismatch')
    return info,archive,menu


def program(source):
    source = replace(source,'kirin-jammy.gz','kirin-jammy-ram.gz',2)
    for old,new in (('len(new) < 8192','len(new) < 9216'),
                    ("2000<after['size']<8192","8192<after['size']<9216"),
                    ("100000000<image['size']<250000000","1000<image['size']<500000"),
                    ("data.count(b'menuentry ')==5","data.count(b'menuentry ')==6")):
        source = replace(source,old,new)
    check(len(shlex.quote(source))<7600,'command length')
    compile(source,'ram-menu','exec')
    return source


MEDIA = """
import hashlib,os,stat,sys,tempfile
from pathlib import Path
def check(ok):
    if not ok:raise ValueError('guard')
def digest(src):
    h=hashlib.sha256()
    with src.open('rb') as f:
        for block in iter(lambda:f.read(1048576),b''):h.update(block)
    return h.hexdigest()
def sync(d):
    fd=os.open(str(d),os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def directory(p):
    s=p.lstat()
    check(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==0 and
          stat.S_IMODE(s.st_mode)==448 and s.st_dev==data.stat().st_dev)
data=Path('/data')
parent=data/'root'
folder=parent/'.kirin-jammy-ram'
dest=folder/'jammy.squashfs'
def main():
    mode,size,sha,anchor,menu=sys.argv[1:]
    size=int(size)
    inp=sys.stdin.buffer
    check(inp.readline(64)==b'KIRIN-RAM-MEDIA\\n' and mode in ('stage','check'))
    check(os.getuid()==0 and os.uname().release=='5.4.96-arm64-desktop')
    check(data.is_mount() and data.stat().st_dev==os.stat('/dev/sdd5').st_rdev)
    check(digest(Path('/boot/grub/custom.cfg'))==menu)
    directory(parent)
    check(parent.stat().st_ino==int(anchor) and 500000000<size<2500000000)
    if mode=='stage':
        fs=os.statvfs(str(data))
        check(fs.f_bavail*fs.f_frsize>size+8*1024**3)
        if not os.path.lexists(str(folder)):
            folder.mkdir(mode=448)
            sync(parent)
        directory(folder)
        check(not os.path.lexists(str(dest)))
        fd,tmp=tempfile.mkstemp(dir=str(folder),prefix='.incoming-')
        try:
            with os.fdopen(fd,'wb') as out:
                left=size
                while left:
                    block=inp.read(min(1048576,left))
                    check(block)
                    out.write(block)
                    left-=len(block)
                check(not inp.read(1))
                out.flush()
                os.fsync(out.fileno())
            check(digest(Path(tmp))==sha)
            os.link(tmp,str(dest))
        finally:
            os.unlink(tmp)
            sync(folder)
    directory(folder)
    s=dest.lstat()
    check(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size==size and s.st_uid==s.st_gid==0 and
          s.st_dev==data.stat().st_dev and stat.S_IMODE(s.st_mode)==384 and digest(dest)==sha)
    print('KIRIN-RAM-MEDIA-OK',flush=True)
main()
"""


def verified_reply(data):
    # UOS can append a separate sudo success notification after stdout.
    rows = data.splitlines()
    return (rows.count(b'KIRIN-RAM-MEDIA-OK') == 1 and
            all(line in (b'KIRIN-RAM-MEDIA-OK',b'Verification successful',b'') for line in rows))


def transfer(target,secret,mode,menu_hash):
    check(mode in ('stage','check'),'mode')
    size,sha = plan.shape.PIN
    anchor = int(json.loads(plan.system_host.MANIFEST.read_text())['device']['anchor'])
    check(re.fullmatch('[0-9a-f]{64}',menu_hash),'menu hash')
    remote = (inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(MEDIA)+
              f' {mode} {size} {sha} {anchor} {menu_hash}')
    env = dict(os.environ, SSH_ASKPASS=(collect.ROOT/'scripts/askpass.sh').as_posix(),
               SSH_ASKPASS_REQUIRE='force', DISPLAY='local:0', KIRIN_ONESHOT=secret)
    cmd = [collect.program('ssh',True),*collect.OPTIONS,'-o','PreferredAuthentications=password',
           '-o','ForwardX11=no','-o','ControlPath=none','-T',target,remote]
    with subprocess.Popen(cmd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
        try:
            p.stdin.write(secret.encode()+b'\nKIRIN-RAM-MEDIA\n')
            if mode=='stage':
                with plan.shape.MEDIA.open('rb') as src:
                    shutil.copyfileobj(src,p.stdin,1024**2)
            p.stdin.close()
            check(p.wait(timeout=450)==0 and verified_reply(p.stdout.read()),
                  'check remote state before continuing')
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    print('RAM media verified',flush=True)


def main():
    from scripts import jammy_ram_host as canonical
    check(len(sys.argv)==3 and sys.argv[1] in ('stage','install','verify','remove')
          and sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',sys.argv[2]),
          'expected stage/install/verify/remove and UOS target')
    mode,target=sys.argv[1:]
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    info,_,_=canonical.prepare(folder)
    host.remote_program('jammy-ram')
    secret=getpass.getpass('UOS SSH (hidden): ')
    if mode in ('stage','install'):
        host.operate(target,secret,'verify',folder,'jammy-watch')
        transfer(target,secret,'stage' if mode=='stage' else 'check',info['before']['sha256'])
        if mode=='stage':
            return
    if mode=='verify':
        transfer(target,secret,'check',info['menu']['sha256'])
    host.operate(target,secret,mode,folder,'jammy-ram')
    if mode!='verify':
        host.operate(target,secret,'verify',folder,'jammy-watch' if mode=='remove' else 'jammy-ram')


if __name__=='__main__':
    main()
