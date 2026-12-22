"""Exercise Ubuntu's first-service observer on a VM without any drives or NICs."""
import subprocess as sp
import tempfile
from pathlib import Path
from lab import build, noble_check, remote
from trial import l420_watch_build as watch, system_build as system


def run():
    noble_check.verified_assets()
    signature=watch.signature()
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='watch-') as tmp:
        folder=Path(tmp)
        initrd=folder/'init.gz'
        initrd.write_bytes(system.home.base()+watch.addon())
        args=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
              '-m','3072','-no-user-config','-nodefaults','-nic','none','-monitor','none',
              '-display','none','-no-reboot','-serial','stdio','-kernel',build.CACHE/'generic.kernel',
              '-initrd',initrd,'-append','console=ttyAMA0 loglevel=4 '+watch.FLAGS]
        log=folder/'console.log'
        with log.open('wb') as out,sp.Popen(args,cwd=folder,stdin=sp.PIPE,stdout=out,stderr=out) as q:
            try:
                remote.wait_for(q,log,b'KIRIN RAM ONLY',105)
                build.check(b'KIRIN CHILD STARTED' in log.read_bytes(),'first service')
                q.stdin.write(b'\n')
                q.stdin.flush()
                build.check(q.wait(timeout=20)==0,'guest exit')
                build.check(watch.signature()==signature,'unchanged')
                (build.CACHE/'l420-watch.txt').write_text(signature)
                print('RAM first service and manual return passed.')
            finally:
                if q.poll() is None:
                    q.kill()


if __name__=='__main__':
    run()
