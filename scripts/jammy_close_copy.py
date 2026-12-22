"""Second interruption only. Stage a sparse journal replay. No activation or writes to originals."""
import shlex
import json
from scripts import jammy_disk_copy as first, jammy_disk_inspect as status, inspect_boot
from lab.build import check
from trial.system_build import replace

DIRTY=dict(first.CLEAN,pending=1,fsck=4,installed=0,marker=0,jammy=0)


def program():
    src=replace(first.program(),'-01','-02',3)
    src=replace(src,"    require(which=='system' and mode in ('clone','activate'),'mode')",
                "    require(which=='system' and mode=='clone','mode')")
    src=replace(src,"    old=validate(src)","    validate(FOLDER/'desktop.before-recovery-01')\n    old=validate(src)")
    src=replace(src,"fs.f_bavail*fs.f_frsize>size+32*1024**3","fs.f_bavail*fs.f_frsize>33*1024**3")
    src=replace(src,"        while pos<end:", """        fs=os.statvfs(str(DATA))
        require(fs.f_bavail*fs.f_frsize>33*1024**3+end-pos,'space')
        while pos<end:""")
    src=replace(src,"        with dst.open('r+b') as f:\n            os.posix_fallocate(f.fileno(),0,size)\n            os.fsync(f.fileno())",
                "        with dst.open('rb') as f: os.fsync(f.fileno())")
    src=replace(src,"not journal(dst) and new.st_blocks*512>=size","not journal(dst)")
    src=src[:src.index("    if mode=='activate':")]+src[src.index("    syncdir()\n    print"):]
    compile(src,'second','exec')
    return src


def execute(run,source,mode):
    cfg=dict(status.layout(),system=status.deploy.blank()[0]['volume'],system_size=32<<30)
    cmd=inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(source)+' '+shlex.quote(json.dumps(cfg))+' '+mode
    check(len(cmd)<8200,'request length')
    data=run(cmd)
    check(('KIRIN-RECOVERY-OK system '+mode).encode() in data.splitlines(),'incomplete')
    print('Verified',mode,flush=True)


def main():
    src=program()
    run=inspect_boot.command_runner(*status.deploy.audit.login(),timeout=1200)
    check(status.inspect(run)==DIRTY,'state changed')
    execute(run,src,'clone')


if __name__=='__main__':
    main()
