"""End-to-end network image check over a localhost-only virtual adapter."""
import gzip
import json
import socket
import subprocess as sp
import tempfile
from pathlib import Path
import time
from lab import build
from lab.remote import wait_for
from trial import network_build as net
from scripts.collect import digest
from scripts.offline_net import CACHE
from lab.build import check


def simulate(kind, *, candidate=False, wireless=False):
    output=net.WIRELESS if wireless else net.CANDIDATE if candidate else net.DIR
    image=(output/net.OUT.name).read_bytes()
    info=json.loads((output/'built.json').read_text())
    check(digest(image)==info['image_sha256'],'image')
    kernel=build.CACHE/(kind+'.kernel')
    check(digest(kernel.read_bytes())==net.records('phase2.json')['payloads'][kernel.name],'VM kernel')
    with tempfile.TemporaryDirectory(prefix='kirin-pair-') as td:
        folder=Path(td)
        sp.run(['ssh-keygen','-q','-t','ed25519','-C','test','-N','','-f','key'],check=True,cwd=td)
        extra=build.Cpio()
        extra.add('test-client',b'from="10.0.2.2" '+(folder/'key.pub').read_bytes())
        early=(net.HERE/'early.sh').read_text()
        early=early.replace('test -x /newroot/sbin/init',"""tar --numeric-owner -xpf /network.tar -C /newroot
cat /test-client > /newroot/etc/kirin/authorized_keys
echo 10.0.2.2 > /newroot/etc/kirin/controller
sed -i "s/== 'r8152'/== 'virtio_net'/; /line = 'SSH '/a\\    print('LAB-SSH '+(HERE/'host.pub').read_text().strip().rsplit(' ',1)[0],flush=True)" /newroot/usr/local/sbin/kirin-net
/bin/busybox ip link set lo up
/bin/busybox ip link set eth0 up
/bin/busybox ip addr add 10.0.2.15/24 dev eth0
test -x /newroot/sbin/init""")
        if candidate:
            # Delay the VM IP until three real, unsuccessful polls after local confirmation.
            early=early.replace("s/== 'r8152'/== 'virtio_net'/","s/'r8152'/'virtio_net'/")
            early=early.replace('/bin/busybox ip addr add 10.0.2.15/24 dev eth0',"""mkdir -p /newroot/run
echo eth0 > /newroot/run/kirin-ethernet
sed -i "/for attempt in range(attempts):/a\\\\        if attempt == 3:\\\\n            quiet([IP,'addr','add','10.0.2.15/24','dev',nic])\\\\n            print('LAB-DELAYED-ADDRESS',flush=True)" /newroot/usr/local/sbin/kirin-net""")
        if wireless:
            # Replace only the missing physical radio with a single simulated NIC.
            # DHCP and the SSH service use the real candidate implementation.
            early=early[:early.index('sed -i')]+"""cat /wireless-helper > /newroot/usr/local/sbin/kirin-net
cat /wireless-cli > /newroot/usr/local/bin/wifi
sed -i "/line = 'SSH '/a\\\\    print('LAB-SSH '+(HERE/'host.pub').read_text().strip().rsplit(' ',1)[0],flush=True)" /newroot/usr/local/sbin/kirin-net
sed -i 's/^        radio()$/        assert request_address() and serve("wlan0")/' /newroot/usr/local/sbin/kirin-net
/bin/busybox ip link set eth0 name wlan0
/bin/busybox ip link set wlan0 up
test -x /newroot/sbin/init
"""+early.split('test -x /newroot/sbin/init',1)[1]
        extra.add('vm-only',early.encode())
        extra.add('TRAILER!!!',mode=0)
        (folder/'vm.gz').write_bytes(image+gzip.compress(extra.raw,mtime=0))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        cmd=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
             '-m','3072','-display','none','-no-user-config','-nodefaults','-monitor','none',
             '-serial','stdio','-no-reboot','-kernel',kernel,'-initrd','vm.gz',
             '-netdev',f'user,id=test,restrict=on,ipv6=off,hostfwd=tcp:127.0.0.1:{port}-10.0.2.15:2222',
             '-device','virtio-net-device,netdev=test','-device','virtio-rng-device',
             '-append','console=ttyAMA0 loglevel=4 '+net.FLAGS.replace('/network-init','/vm-only')]
        log=folder/'serial'
        with log.open('wb') as out, sp.Popen(cmd,cwd=td,stdin=sp.PIPE,stdout=out,stderr=sp.STDOUT) as vm:
            try:
                wait_for(vm,log,rb'KIRIN INPUT',100)
                check(b'LAB-SSH' not in log.read_bytes(),'premature listener')
                vm.stdin.write(b'\n')
                vm.stdin.flush()
                match=wait_for(vm,log,rb'LAB-SSH (ssh-ed25519 [A-Za-z0-9+/=]+)$',95 if wireless else 40)
                if candidate:
                    serial=log.read_bytes()
                    check(serial.index(b'KIRIN READY') < serial.index(b'LAB-DELAYED-ADDRESS')
                          < serial.index(b'LAB-SSH'),'address delay not exercised')
                (folder/'known').write_bytes(f'[127.0.0.1]:{port} '.encode()+match[1]+b'\n')
                opts=['-F','none','-o',f'Port={port}','-o','BatchMode=yes','-i','key',
                      '-o','UserKnownHostsFile=known','-o','GlobalKnownHostsFile=none',
                      '-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes','-o','IdentityAgent=none',
                      '-o','PreferredAuthentications=publickey','-o','ConnectTimeout=10']
                host='ubuntu@127.0.0.1'
                def call(tool,*args):
                    return sp.check_output([tool,*opts,*args],cwd=td,timeout=40,stdin=sp.DEVNULL).strip()
                time.sleep(1)
                check(call('ssh',host,'id -u') == b'1000','remote user')
                tools=call('ssh',host,'set -e; test -s /vendor/etc/cfg_noah_nr_vb.ini; iw --version; wpa_supplicant -v; rfkill --version')
                check(b'wpa_supplicant' in tools,'supplicant')
                if candidate or wireless:
                    # Simulated profile and absent interface. No real radio or credentials.
                    version=call('ssh',host,"""set -eu
export LC_ALL=C LD_LIBRARY_PATH=/opt/kirin-wifi OPENSSL_CONF=/dev/null
client=/opt/kirin-wifi/wpa_supplicant
ldd "$client" | grep -Fq '/opt/kirin-wifi/libcrypto.so.1.1'
ldd "$client" | grep -Fq '/opt/kirin-wifi/libssl.so.1.1'
cfg=$(mktemp)
printf 'network={\\nssid=74657374\\nkey_mgmt=WPA-PSK\\npsk=%064d\\n}\\n' 0 > "$cfg"
msg=$("$client" -Dnl80211 -ikirinabsent -c "$cfg" -d 2>&1 || true)
case "$msg" in *"unknown global"*|*"Failed to read"*|*"failed to parse"*) echo 'Profile check failed' >&2; exit 1 ;; esac
echo "$msg" | grep -q 'kirinabsent' || { echo 'Device check missing' >&2; exit 1; }
"$client" -v""")
                    check(b'v2.9' in version,'factory client not loadable')
                bundle=(CACHE/'wireless.tar').read_bytes()
                (folder/'out.tar').write_bytes(bundle)
                call('scp','-q','out.tar',host+':transfer.tar')
                call('scp','-q',host+':transfer.tar','received.tar')
                check(bundle==(folder/'received.tar').read_bytes(),'round trip')
                if wireless:
                    check(call('ssh',host,'test ! -e /sys/class/net/eth0 && test -d /sys/class/net/wlan0 && cat /run/radio-status').find(b'DHCP lease received')>=0,'DHCP missing')
                vm.stdin.write(b'exit\n')
                vm.stdin.flush()
                check(vm.wait(timeout=30)==0 and b'Session ended: 0' in log.read_bytes(),'exit')
            except Exception:
                print(log.read_text(errors='replace')[-720:])
                raise
            finally:
                if vm.poll() is None:
                    vm.kill()
    report=dict(kernel=build.KERNELS[kind],ssh_uid=1000,scp_roundtrip=True,wireless_tools=True,
                exit_reboot=True,image_sha256=info['image_sha256'])
    if candidate:
        report.update(delayed_ipv4=True,hisi_loaded=True)
    if wireless:
        report.update(single_interface_dhcp=True,hisi_loaded=True)
    (output/(kind+'.json')).write_text(json.dumps(report,indent=2),encoding='utf8')
    print(kind,'SSH, SCP round trip, Wi-Fi tools and exit passed',flush=True)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel',choices=['generic','aws'])
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--candidate',action='store_true')
    modes.add_argument('--wireless',action='store_true')
    opts=parser.parse_args()
    simulate(opts.kernel,candidate=opts.candidate,wireless=opts.wireless)
