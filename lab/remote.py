"""Windows -> disposable QEMU Ubuntu SSH/SCP test. No physical disks, LAN or externally routable NIC."""
import gzip
import io
import json
import re
import socket
import stat
import subprocess as sp
import tarfile
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from lab import build
from lab.build import check
from scripts import offline_net as offline
from trial import build as trial

ROOT = Path(__file__).resolve().parents[1]


def bundle(manifest):
    data = io.BytesIO()
    sums = []
    with tarfile.open(fileobj=data, mode='w') as archive:
        for name, rec in sorted(manifest['packages'].items()):
            item = offline.CACHE / Path(rec['Filename']).name
            raw = item.read_bytes()
            check(sha256(raw).hexdigest() == rec['SHA256'], 'changed package')
            sums.append(rec['SHA256'] + '  ' + name + '.deb\n')
            info = tarfile.TarInfo(name + '.deb')
            info.size = len(raw)
            archive.addfile(info,io.BytesIO(raw))
        raw = ''.join(sums).encode()
        info = tarfile.TarInfo('SHA256SUMS')
        info.size = len(raw)
        archive.addfile(info,io.BytesIO(raw))
    return data.getvalue()


def fixture(folder, digest):
    image = (trial.CACHE/'wired/kirin-ubuntu-ram.gz').read_bytes()
    pinned = json.loads((ROOT/'evidence/wired.json').read_text())
    check(sha256(image).hexdigest() == pinned['image_sha256'],'unverified trial image')
    extra = build.Cpio()
    script = (build.LAB/'remote-check.sh').read_bytes().replace(b'@HASH@',digest.encode())
    extra.add('check.sh', script)
    extra.add('public_key', (folder/'client.pub').read_bytes(),stat.S_IFREG|0o644)
    extra.add('settings', (trial.HERE/'ssh-local.conf').read_bytes(),stat.S_IFREG|0o644)
    early = (trial.HERE/'early.sh').read_text(encoding='utf8').split('if [ "$terminal" = 1 ]; then')[0]
    extra.add('transfer-init',(early + """
mkdir -p /newroot/etc/kirin
cat /public_key > /newroot/etc/kirin/authorized_keys
cat /settings > /newroot/etc/kirin/ssh-local.conf
cat /check.sh > /newroot/check.sh
trap - EXIT
exec switch_root /newroot /bin/bash /check.sh
""").encode())
    extra.add('TRAILER!!!',mode=0)
    (folder/'lab.gz').write_bytes(image + gzip.compress(extra.raw,mtime=0))


def wait_for(vm, log, pattern, seconds):
    for _ in range(seconds*4):
        data = log.read_bytes().replace(b'\r',b'')
        match = re.search(pattern,data,re.M)
        if match:
            return match
        if vm.poll() is not None or b'LAB-FAILED' in data or b'Kernel panic' in data:
            break
        time.sleep(.25)
    print(data[-1100:].decode(errors='replace'))
    raise RuntimeError('lab checkpoint failed')


def run(kind='generic'):
    manifest = offline.stage()
    data = bundle(manifest)
    digest = sha256(data).hexdigest()
    kernel = build.CACHE/(kind+'.kernel')
    pins = json.loads((ROOT/'evidence/phase2.json').read_text())['payloads']
    check(sha256(kernel.read_bytes()).hexdigest()==pins[kernel.name], 'unverified VM kernel')
    with tempfile.TemporaryDirectory(prefix='kirin-lab-') as td:
        work = Path(td)
        sp.run(['ssh-keygen','-q','-t','ed25519','-C','lab','-f','client','-N',''],check=True,cwd=td)
        (work/'wireless.tar').write_bytes(data)
        fixture(work,digest)
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            port=s.getsockname()[1]
        cmd = [build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
               '-m','3072','-display','none','-no-user-config','-nodefaults','-monitor','none',
               '-serial','stdio','-no-reboot','-kernel',kernel,'-initrd','lab.gz',
               '-netdev',f'user,id=vm,restrict=on,ipv6=off,hostfwd=tcp:127.0.0.1:{port}-10.0.2.15:2222',
               '-device','virtio-net-device,netdev=vm','-device','virtio-rng-device',
               '-append','console=ttyAMA0 loglevel=4 '+trial.TERMINAL_FLAGS+' rdinit=/transfer-init kirin_lab_transfer']
        log = work/'serial'
        with log.open('wb') as out, sp.Popen(cmd,cwd=td,stdin=sp.DEVNULL,stdout=out,stderr=sp.STDOUT) as vm:
            try:
                match = wait_for(vm,log,rb'^LAB-SSH (ssh-ed25519 [A-Za-z0-9+/=]+)$',100)
                (work/'known_hosts').write_bytes(f'[127.0.0.1]:{port} '.encode()+match.group(1)+b'\n')
                opts=['-F','none','-i','client','-o',f'Port={port}','-o','BatchMode=yes',
                      '-o','UserKnownHostsFile=known_hosts','-o','GlobalKnownHostsFile=none',
                      '-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes','-o','IdentityAgent=none',
                      '-o','PreferredAuthentications=publickey','-o','ConnectTimeout=12']
                host='ubuntu@127.0.0.1'
                def call(prog,*args):
                    return sp.check_output([prog,*opts,*args],cwd=td,timeout=50,stdin=sp.DEVNULL).strip()
                check(call('ssh',host,'id -u') == b'1000', 'remote UID')
                print('SSH ordinary user OK',flush=True)
                call('scp','-q','wireless.tar',host+':wireless.tar')
                result = call('ssh',host,'sha256sum wireless.tar && touch received')
                check(result.split()[0].decode() == digest, 'transfer digest')
                wait_for(vm,log,rb'^LAB-OFFLINE-OK$',120)
                print('SCP and offline installation OK',flush=True)
            except Exception:
                print(log.read_text(encoding='utf8',errors='replace')[-780:])
                raise
            finally:
                if vm.poll() is None:
                    vm.kill()
        (offline.CACHE/'wireless.tar').write_bytes(data)
        report = {'kernel':build.KERNELS[kind], 'guest':'Ubuntu 24.04 ARM64 QEMU',
                  'ssh_uid':1000, 'loopback_only':True, 'external_network':False,
                  'bundle_sha256':digest,'bytes':len(data),'offline_dpkg_audit_ok':True,
                  'tools_checked':['iw','rfkill','wpa_supplicant'],'manifest':manifest}
        (offline.CACHE/(kind+'-report.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf8',newline='\n')


if __name__ == '__main__':
    run()
