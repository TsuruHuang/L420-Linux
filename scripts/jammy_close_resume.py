"""Compare the interrupted staging copy to its inactive source. Only fill absent data."""
from scripts import jammy_close_copy as stage, inspect_boot
from trial.system_build import replace

SCAN=r"""
    new=validate(dst)
    require(journal(dst) and new.st_blocks*512==size-12980812*1024,'staging changed')
    require(os.path.exists('/proc/self/ns/pid'),'pid support')
    missing=0
    zero=bytes(4096)
    with src.open('rb') as a,dst.open('rb') as b:
        for i in range(0,size,2**20):
            x=a.read(2**20)
            y=b.read(2**20)
            require(len(x)==len(y)==2**20,'read')
            if x==y: continue
            for j in range(0,len(x),4096):
                if x[j:j+4096]!=y[j:j+4096]:
                    require(y[j:j+4096]==zero,'different data')
                    missing+=4096
    print('verified existing blocks, missing KiB',missing//1024)
"""


def source(fill=False):
    s=stage.program()
    s=s[:s.index('def copy_extents')]+s[s.index('def journal'):]
    scan=SCAN
    if fill:
        scan=replace(scan,"dst.open('rb')","dst.open('r+b')")
        scan=replace(scan,"                    missing+=4096","""                    missing+=4096
                    require(missing<=605868*1024,'gap')
                    require(os.pwrite(b.fileno(),x[j:j+4096],i+j)==4096,'write')
            require(os.pread(b.fileno(),len(x),i)==x,'readback')
        os.fsync(b.fileno())
    require(missing==605868*1024 and old.st_mtime_ns==validate(src).st_mtime_ns,'changed')
    tool('/sbin/e2fsck','-p','-E','journal_only',str(dst))
    with dst.open('rb') as f: os.fsync(f.fileno())""")
        scan="    fs=os.statvfs(str(DATA))\n    require(fs.f_bavail*fs.f_frsize>33*1024**3,'space')\n"+scan
        scan+=s[s.index('    new=validate(dst)'):s.index('cfg=json.loads')]
    s=s[:s.index("    os.umask")]+scan+s[s.index('cfg=json.loads'):]
    compile(s,'scan','exec')
    return s


def finish():
    run=inspect_boot.command_runner(*stage.status.deploy.audit.login(),timeout=1200)
    stage.execute(run,source(True),'clone')


if __name__=='__main__':
    import shlex,json
    status=stage.status
    run=inspect_boot.command_runner(*status.deploy.audit.login(),timeout=900)
    cfg=dict(status.layout(),system=status.deploy.blank()[0]['volume'],system_size=32<<30)
    print(run(inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(source())+' '+shlex.quote(json.dumps(cfg))+' clone'))
