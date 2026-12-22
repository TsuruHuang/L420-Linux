"""Reserve only the new, checked copy. No original or backup name is changed."""
from scripts import jammy_close_copy as stage, inspect_boot
from trial.system_build import replace
import json
import shlex


def program(reserve=False):
    s=stage.program()
    s=s[:s.index('def copy_extents')]+s[s.index('def journal'):]
    s=s[:s.index('    os.umask')]+s[s.index('    new=validate(dst)'):]
    extra="""
    require(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online')),'ac')
    gap=size-new.st_blocks*512
    fs=os.statvfs(str(DATA))
    require(0<gap<13*1024**3 and fs.f_bavail*fs.f_frsize>gap+21*1024**3,'space')
    with dst.open('r+b') as f:
        require(os.path.samestat(new,os.fstat(f.fileno())),'changed')
        os.posix_fallocate(f.fileno(),0,size)
        os.fsync(f.fileno())
    check_desktop(dst,cfg['system'])
    tool('/sbin/e2fsck','-fn',str(dst))
""" if reserve else ""
    s=replace(s,"    syncdir()\n    print('KIRIN-RECOVERY-OK',which,mode)",extra+"""
    require(os.path.samestat(new,validate(dst)) and dst.stat().st_blocks*512>=size,'allocation')
    fs=os.statvfs(str(DATA))
    print('READY',fs.f_bavail*fs.f_frsize//2**20)
""")
    s=s[:s.index('def syncdir')]+s[s.index('def check_desktop'):]
    compile(s,'check-new','exec')
    return s


def verify(run,reserve=False):
    status=stage.status
    cfg=dict(status.layout(),system=status.deploy.blank()[0]['volume'],system_size=32<<30)
    cmd=inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(program(reserve))+' '+shlex.quote(json.dumps(cfg))+' clone'
    stage.check(len(cmd)<8200,'command length')
    result=run(cmd)
    row,=[line for line in result.splitlines() if line.startswith(b'READY ')]
    print('Verified desktop. Available MiB:',int(row.split()[1]),flush=True)


if __name__=='__main__':
    verify(inspect_boot.command_runner(*stage.status.deploy.audit.login(),timeout=600))
