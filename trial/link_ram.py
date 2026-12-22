"""Keep the wireless client, driver calls and DHCP in a RAM-only mount tree."""
import ctypes
import os
from pathlib import Path
import runpy
import socket
import time


def start_link(simulated):
    # Fork before any loop is attached. Only the network devices stay shared.
    pid=os.fork()
    if pid==0:
        try:
            if ctypes.CDLL(None).unshare(0x00020000)!=0:
                raise RuntimeError('unshare')
            cmd('mount','--make-rprivate','/')
            require(cmd('findmnt','-nro','FSTYPE','/')=='tmpfs' and
                    not holder.is_mount() and not root.is_mount() and not home.is_mount(),'isolation')
            os.setsid()
            os.environ.clear()
            os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
            stack=runpy.run_path('/usr/local/sbin/kirin-stack')
            stack['HERE'].mkdir(mode=0o700)
            stack['connect'].__globals__['serve']=request_login
            if simulated:
                require(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'fixture')
                stack['status']('Isolated radio simulation')
                server=socket.socket(socket.AF_UNIX)
                server.bind('/run/kirin-radio')
                os.chown('/run/kirin-radio',0,1000)
                os.chmod('/run/kirin-radio',0o660)
                server.listen(1)
                Path('/run/link-sim').touch(exist_ok=False)
                with server.accept()[0] as peer:
                    require(peer.recv(4)==b'ping','probe')
                    peer.sendall(b'pong')
                while True:
                    time.sleep(10)
            stack['radio']()
        except BaseException as e:
            print('KIRIN LINK - stopped',type(e).__name__,flush=True)
            os._exit(1)
        os._exit(0)
    marker=Path('/run/link-sim' if simulated else '/run/kirin-radio')
    for _ in range(200):
        require(os.waitpid(pid,os.WNOHANG)[0]==0,'RAM helper stopped')
        if (marker.is_file() if simulated else marker.is_socket()):
            ns=Path('/proc')/str(pid)/'ns/mnt'
            require(not os.path.samefile(ns,'/proc/1/ns/mnt'),'shared mounts')
            print('KIRIN LINK - Radio helper isolated in RAM.',flush=True)
            return
        time.sleep(.25)
    raise RuntimeError('radio timeout')


def request_login(nic):
    # The caller stays in RAM. The disk session independently checks the LAN
    # and starts the paired SSH server using its own persistent host key.
    if nic!='wlan0':
        return False
    Path('/run/link-connected').touch(exist_ok=False)
    for _ in range(80):
        if Path('/run/link-login').is_file():
            return Path('/run/link-login').read_text()=='ok'
        time.sleep(.25)
    return False


def bridge():
    # Bind just these two objects, never expose the supervisor's /run.
    for name in ('radio-status','kirin-radio'):
        source=Path('/run')/name
        require(source.is_socket() if name=='kirin-radio' else source.is_file(),'radio object')
        dest=root/'run'/name
        dest.touch(exist_ok=False)
        cmd('mount','--bind',str(source),str(dest))
    src=Path('/etc/resolv.conf')
    dst=root/'etc/resolv.conf'
    require(all(p.resolve()==p and p.is_file() and p.stat().st_uid==0 for p in (src,dst)),'resolver')
    cmd('mount','--bind',str(src),str(dst))
