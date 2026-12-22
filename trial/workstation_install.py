"""Runs in a new subdirectory of the enrolled ext4 system, before starting any desktop."""
import json
import os
from pathlib import Path
import subprocess as sp
import threading

PANEL = Path('/panel')
PACKAGES = PANEL/'offline'
READY = Path('/etc/kirin/workstation-v1')
BASE = ('gnome-shell','gnome-text-editor','gnome-calculator','gnome-font-viewer','xterm','xserver-xorg-core')


def checked():
    return (os.getuid()==0 and 'kirin_station' in Path('/proc/cmdline').read_text().split() and
            Path('/run/kirin-system-ready').is_file() and
            Path('/etc/kirin/workstation-copy').is_file() and
            sp.check_output(['findmnt','-nro','FSTYPE','/']).strip()==b'ext4' and
            Path('/home/ubuntu').is_mount() and PANEL.is_mount())


def install(*names):
    if not checked():
        raise RuntimeError('wrong session')
    env = dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',HOME='/root',LANG='C',
               DEBIAN_FRONTEND='noninteractive',DEBCONF_NONINTERACTIVE_SEEN='true')
    empty = Path('/run/kirin-apt')
    empty.mkdir(mode=0o700,exist_ok=True)
    (empty/'sources.list').touch()
    cmd = ['unshare','--net','apt-get','--no-remove','--no-install-recommends','-y',
           '-o','Dir::Etc::sourcelist=/run/kirin-apt/sources.list','-o','Dir::Etc::sourceparts=/run/kirin-apt',
           '-o','DPkg::Options::=--force-confold','-o','Dpkg::Use-Pty=0',
           'install',*[str(PACKAGES/(name+'.deb')) for name in names]]
    with open('/run/apt-station.log','wb') as log:
        with sp.Popen(cmd, env=env, stdout=sp.PIPE, stderr=sp.STDOUT, stdin=sp.DEVNULL) as result:
            def progress():
                count=0
                for line in result.stdout:
                    log.write(line)
                    if line.startswith((b'Unpacking ', b'Setting up ')):
                        count+=1
                        if count%50==0:
                            print('KIRIN - Package steps completed:',count,flush=True)
            worker=threading.Thread(target=progress)
            worker.start()
            result.wait()
            worker.join()
    if result.returncode:
        raise RuntimeError('offline package install')
    if sp.check_output(['dpkg','--audit']).strip():
        raise RuntimeError('package audit')


def provision():
    if not checked():
        raise RuntimeError('unexpected desktop root')
    if not READY.exists():
        print('KIRIN - Installing Ubuntu desktop. Keep power connected.',flush=True)
        packages = json.loads((PANEL/'packages.json').read_text())
        if len(packages)!=380 or not set(BASE)<=set(packages):
            raise ValueError('unexpected package set')
        policy = Path('/usr/sbin/policy-rc.d')
        if not policy.exists():
            with policy.open('x') as f:
                f.write('#!/bin/sh\nexit 101\n')
                os.fchmod(f.fileno(),0o755)
        if sp.run([str(policy),'kirin','start']).returncode != 101:
            raise RuntimeError('service policy')
        install(*packages)
        os.sync()
        with READY.open('x') as f:
            f.write('1\n')
        os.sync()
    if READY.read_text()!='1\n':
        raise RuntimeError('station version')
    for name in BASE:
        if sp.check_output(['dpkg-query','-W','-f=${db:Status-Status}',name])!=b'installed':
            raise RuntimeError('desktop package '+name)
    print('KIRIN - Desktop packages ready.',flush=True)
