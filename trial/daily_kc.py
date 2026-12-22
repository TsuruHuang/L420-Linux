#!/usr/bin/python3 -ISB
"""User-only Daily CLI. With no arguments, run a bounded offline test."""
import ctypes
import hashlib
import os
from pathlib import Path
import signal
import stat
import sys
import tempfile
import time

HOME=Path('/home/ubuntu')
KIT=HOME/'bin/kirin-tools-v1'
CODEX=KIT/'bin/codex'
RG=KIT/'codex-path/rg'
RUNTIME=Path('/run/user/1000')
PINS={'codex':'fc56ff3620a5b77ec2514f989311e9fcfd5ecef297d2bd8586fa88fa39ee3511',
      'rg':'f27e3e91d65cb9c31bbc607444a9d315ad5657ac4f2794991832d5d1f9e8b2f7'}


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def verified(path):
    st=path.lstat()
    require(path.resolve()==path and stat.S_ISREG(st.st_mode) and st.st_uid==1000
            and not st.st_mode&0o022 and st.st_size<=310000000,'FILE')
    sha=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''):
            sha.update(chunk)
    require(sha.hexdigest()==PINS[path.name],'HASH')
    return path


def memory_copy():
    fs=os.statvfs(RUNTIME)
    if (fs.f_flag&os.ST_NOEXEC or
            not any(line.split()[1:3]==[str(RUNTIME),'tmpfs']
                    for line in Path('/proc/mounts').read_text().splitlines())):
        return None
    work=RUNTIME/'kirin-cli-v1'
    work.mkdir(mode=0o700,exist_ok=True)
    require(work.resolve()==work and work.stat().st_uid==1000
            and stat.S_IMODE(work.stat().st_mode)==0o700,'RAM')
    bindir=work/'bin'
    bindir.mkdir(mode=0o700,exist_ok=True)
    require(bindir.resolve()==bindir and bindir.stat().st_uid==1000
            and stat.S_IMODE(bindir.stat().st_mode)==0o700,'RAM bin')
    for name in ('codex-package.json','codex-resources','codex-path',
                 'bin/codex-exec-server','bin/codex-code-mode-host'):
        link=work/name
        if not link.is_symlink():
            link.symlink_to(KIT/name)
        require(link.resolve()==KIT/name,'RAM assets')
    path=bindir/'codex'
    if not path.exists():
        if fs.f_bavail*fs.f_frsize<512*1024**2:
            return None
        with tempfile.NamedTemporaryFile(dir=work) as f, CODEX.open('rb') as src:
            for chunk in iter(lambda:src.read(1048576),b''):
                f.write(chunk)
            f.flush()
            os.fchmod(f.fileno(),0o500)
            os.link(f.name,path)
    return verified(path)


def env(home):
    return dict(HOME=str(home),CODEX_HOME=str(home/'.codex'),USER='ubuntu',LOGNAME='ubuntu',
                PATH=f'{KIT}/bin:{KIT}/codex-path:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin',
                LANG='C.UTF-8',GIT_CONFIG_NOSYSTEM='1',GIT_PAGER='cat',TMPDIR='/tmp')


def restrict():
    # PR_SET_NO_NEW_PRIVS. This process and its descendants cannot gain privileges via exec.
    require(ctypes.CDLL(None).prctl(38,1,0,0,0)==0,'PRIV')


def phase(pid,reader):
    # The close-on-exec pipe tells us whether the image transition completed.
    # No ptrace or /proc/PID/syscall read while exec might hold a lock.
    try:
        state='app' if os.read(reader,1)==b'' else 'other'
    except BlockingIOError:
        state='exec'
    proc=Path('/proc')/str(pid)
    try:
        wait=(proc/'wchan').read_text().strip()
    except OSError:
        return state+'-unknown'
    return state+'-'+('verify' if wait=='access_verify' else 'wait')


def trial(home,exe,args,want,seconds):
    # Keep the parent independent even if execve itself has not returned.
    with tempfile.TemporaryFile(dir=home) as out,open('/dev/null','r+b') as null:
        reader,writer=os.pipe2(os.O_CLOEXEC|os.O_NONBLOCK)
        pid=os.fork()
        if pid==0:
            try:
                os.setsid()
                os.dup2(null.fileno(),0)
                os.dup2(out.fileno(),1)
                os.dup2(null.fileno(),2)
                os.chdir(home)
                restrict()
                os.execve(exe,[str(exe),*args],env(home))
            finally:
                os._exit(126)
        os.close(writer)
        done=False
        end=time.monotonic()+seconds
        try:
            while time.monotonic()<end:
                found,status=os.waitpid(pid,os.WNOHANG)
                if found:
                    done=True
                    out.seek(0)
                    return 'ok' if status==0 and want in out.read(100000) else 'exit'+str(os.waitstatus_to_exitcode(status))
                time.sleep(.1)
            return phase(pid,reader)
        finally:
            os.close(reader)
            if not done:
                try:
                    os.killpg(pid,signal.SIGKILL)
                except ProcessLookupError:
                    try:
                        os.kill(pid,signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                for _ in range(30):
                    if os.waitpid(pid,os.WNOHANG)[0]:
                        break
                    time.sleep(.1)
                else:
                    raise SystemExit('STOP pending')


def check():
    with tempfile.TemporaryDirectory(dir=HOME,prefix='.kirin-check.') as tmp:
        home=Path(tmp)
        (home/'.codex').mkdir(mode=0o700)
        result=['rg='+trial(home,RG,['--version'],b'ripgrep',8)]
        for label in ('home','ram'):
            exe=CODEX if label=='home' else memory_copy()
            if exe is None:
                result.append(label+'=skip')
                break
            print('Testing',label,flush=True)
            version=trial(home,exe,['--version'],b'0.178.0',18)
            result.append(label+'='+version)
            if version!='ok':
                continue
            print('CLI 0.178.0',flush=True)
            for stage,args,want in (('help',['exec','--help'],b'codex exec'),
                                    ('sandbox',['sandbox','--','python3','-c','print(6*7)'],b'42')):
                value=trial(home,exe,args,want,45)
                result.append(stage+'='+value)
                if value!='ok':
                    break
            break
        print('RESULT',' '.join(result),flush=True)
        return 0 if result[-1]=='sandbox=ok' else 1


def main(argv):
    require(os.getuid()==os.geteuid()==1000 and Path.home()==HOME
            and 'kirin_daily' in Path('/proc/cmdline').read_text().split(),'Wrong system')
    os.umask(0o077)
    verified(CODEX)
    verified(RG)
    if not argv:
        return check()
    require(argv[0] in ('home','ram'),'Usage: kc [home|ram [arguments...]]')
    path=CODEX if argv[0]=='home' else memory_copy()
    require(path is not None,'RAM unavailable')
    (HOME/'.codex').mkdir(mode=0o700,exist_ok=True)
    restrict()
    settings=env(HOME)
    settings.update({k:os.environ[k] for k in ('TERM','COLORTERM','XDG_RUNTIME_DIR') if k in os.environ})
    os.execve(path,[str(path),*argv[1:]],settings)


if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))
