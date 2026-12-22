"""Observe the first Ubuntu service on a diskless boot. No policy changes or mounts."""
import ctypes
import os
from pathlib import Path
import re
import signal
import sys
import time


def disposable():
    for line in Path('/proc/self/mounts').read_text().splitlines():
        dev,point,kind,*_ = line.split()
        if dev.startswith('/dev/') or (point=='/' and kind!='tmpfs'):
            return False
    return len(Path('/proc/swaps').read_text().splitlines())==1


def snapshot():
    print('KIRIN CHILD', 'STARTED' if Path('/run/child-ok').exists() else 'WAITING',flush=True)
    tasks=[]
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal() or int(p.name)==os.getpid():
            continue
        try:
            status=(p/'status').read_text()
            name=(p/'comm').read_text().strip()
            state=re.search(r'^State:\s+(\S)',status,re.M)[1]
            parent=re.search(r'^PPid:\s+(\d+)',status,re.M)[1]
            if p.name!='1' and (parent=='2' or state!='D' and 'systemd' not in name):
                continue
            wait=(p/'wchan').read_text().strip()
            if not re.fullmatch('[a-zA-Z_][a-zA-Z0-9_]*',wait):
                wait='unknown'
            try:
                stack=re.findall(r'\]\s+([a-zA-Z_][a-zA-Z_0-9]*)\+',(p/'stack').read_text())
            except OSError:
                stack=[]
            tasks.append((int(p.name),name,state,wait,' '.join(stack[:8])))
        except (OSError,TypeError):
            continue
    for row in sorted(tasks)[:6]:
        print(*row,flush=True)


def watch():
    os.setsid()
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    for delay in (12,25):
        time.sleep(delay)
        snapshot()
        if Path('/run/child-ok').exists():
            break
    if not disposable():
        return
    print('KIRIN RAM ONLY. Press ENTER to restart after confirmation.',flush=True)
    with open('/dev/'+sys.argv[1],'rb',buffering=0) as tty:
        while True:
            key=tty.read(1)
            if key in (b'\r',b'\n'):
                if disposable():
                    print('RAM return',flush=True)
                    ctypes.CDLL(None).reboot(0x01234567)
                return
            if not key:
                return


if __name__=='__main__':
    args=Path('/proc/cmdline').read_text().split()
    if (os.getpid()!=1 or os.getuid()!=0 or sys.argv[1] not in ('tty1','ttyAMA0') or
            not {'kirin_watch','noresume','systemd.unit=kirin.target'}<=set(args)
            or not disposable()):
        raise SystemExit('probe context')
    if not os.fork():
        watch()
        os._exit(0)
    os.execve('/sbin/init',['/sbin/init'],dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LANG='C.UTF-8'))
