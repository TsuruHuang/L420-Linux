"""Start paired login in the Ubuntu session only after the RAM helper has a lease."""
import os
from pathlib import Path
import runpy
import time


def main():
    base=Path('/.kirin-ram/base')
    shared=base/'run'
    if (os.getuid()!=0 or 'kirin_remote' not in Path('/proc/cmdline').read_text().split()
            or not Path('/run/kirin-system-ready').is_file()):
        raise RuntimeError('session')
    stack=runpy.run_path(str(base/'usr/local/sbin/kirin-stack'))
    quiet=stack['quiet']
    if quiet(['findmnt','-nro','FSTYPE','/']).strip()!=b'ext4':
        raise RuntimeError('root')
    if (shared/'link-sim').exists():
        if b'linux,dummy-virt' not in Path('/proc/device-tree/compatible').read_bytes():
            raise RuntimeError('fixture')
        print('KIRIN LINK - Simulation ready.',flush=True)
        return
    if not Path('/run/kirin-radio').is_socket():
        raise RuntimeError('missing socket')
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
    private=stack['HERE']
    private.mkdir(mode=0o700)
    for name in ('host','host.pub'):
        f=Path('/etc/kirin')/name
        if not f.is_file():
            raise RuntimeError('missing key')
        (private/name).symlink_to(f)
    Path('/run/sshd').mkdir(mode=0o755,exist_ok=True)
    Path('/dev/pts').mkdir(exist_ok=True)
    if not os.path.ismount('/dev/pts'):
        quiet(['mount','-t','devpts','devpts','/dev/pts','-o','gid=5,mode=620'])
    print('KIRIN LINK - Type wifi to connect.',flush=True)
    while not (shared/'link-connected').exists():
        time.sleep(.25)
    result='failed'
    try:
        # Recheck address and controller subnet in this namespace.
        if stack['serve']('wlan0'):
            result='ok'
    finally:
        (shared/'link-login.tmp').write_text(result)
        (shared/'link-login.tmp').rename(shared/'link-login')


if __name__=='__main__':
    main()
