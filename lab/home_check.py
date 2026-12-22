"""Disposable ARM64 tests for the persistent home, no physical disks or network."""
import json
from pathlib import Path
import time
import subprocess as sp
import tempfile
import uuid
from lab import build, vm
from lab.build import check
from lab.remote import wait_for
from trial import home_build as home
from scripts.collect import digest

SPEC = dict(disk='vda',size=128*vm.MIB,anchor=12,parts=[[s*2048,n*2048] for _,s,n in vm.PARTS],
            data='11111111-2222-4333-8444-555555555555',home='22222222-2222-4333-8444-555555555555',
            swap='33333333-2222-4333-8444-555555555555')


def seed(extra_data_mib=0,*,system=False):
    c=build.Cpio()
    script=b'''#!/bin/dash
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
grep -qw kirin_home_lab /proc/cmdline
grep -q 'linux,dummy-virt' /proc/device-tree/compatible
test "$(dd if=/dev/vda bs=512 skip=64 count=1 2>/dev/null | head -c16)" = KIRIN-LAB-GPT-01
test "$(blockdev --getsize64 /dev/vda5)" = 402653184
mke2fs -q -F -t ext4 -b 4096 -U 11111111-2222-4333-8444-555555555555 -L _dde_data -E lazy_itable_init=0,lazy_journal_init=0 /dev/vda5
mount -t ext4 /dev/vda5 /host
/bin/busybox chown 1000:1000 /host
mkdir -m 700 /host/root
test "$(stat -c %i /host/root)" = 12
echo 'protected data fixture' > /host/notes.txt
mkdir -m 700 /host/root/.kirin-ubuntu-v1
f=/host/root/.kirin-ubuntu-v1/home.img
umask 077
fallocate -l 128M "$f"
mke2fs -q -F -t ext4 -b 4096 -U 22222222-2222-4333-8444-555555555555 -L KirinHome -E root_owner=1000:1000,nodiscard,lazy_itable_init=0,lazy_journal_init=0 "$f"
umount /host
echo LAB-SEEDED
reboot -f
'''
    check(extra_data_mib in (0,1024),'fixture size')
    if system:
        check(extra_data_mib==1024,'system fixture size')
        script=script.replace(b'402653184',str(1408*vm.MIB).encode()).replace(b'umount /host',b'''f=/host/root/.kirin-ubuntu-v1/system.img
fallocate -l 1024M "$f"
mke2fs -q -F -t ext4 -b 4096 -U 44444444-2222-4333-8444-555555555555 -L KirinSystem -E nodiscard,lazy_itable_init=0,lazy_journal_init=0 "$f"
fallocate -l 1024M "$f"
umount /host''')
    elif extra_data_mib:
        script=script.replace(b'402653184',str((384+extra_data_mib)*vm.MIB).encode()).replace(b'128M',b'1024M')
    c.add('home-lab-only',script)
    c.add('TRAILER!!!',mode=0)
    data=(build.CACHE/'aws.cpio').read_bytes()
    check(digest(data)==home.net.records('phase2.json')['payloads']['aws.cpio'],'seed tools')
    return data+bytes(c.raw)


def trial(folder,case,kind='aws',*,extra_data_mib=0,linked=False):
    disk=folder/'home.raw'
    vm.fixture(disk,folder,extra_data_mib=extra_data_mib)
    kernel=build.CACHE/(kind+'.kernel')
    check(digest(kernel.read_bytes())==home.net.records('phase2.json')['payloads'][kernel.name],'kernel')
    flags='kirin_home_lab rdinit=/home-lab-only' if case=='seed' else home.FLAGS
    if case in ('install','recheck'):
        flags=flags.replace('/home-init','/tools-lab')
    if case.startswith('system-'):
        from trial.system_build import FLAGS
        flags=FLAGS
    opts=[build.QEMU,'-machine','virt,gic-version=3','-accel','tcg','-cpu','max','-smp','2',
          '-m','3072','-no-user-config','-nodefaults','-nic','none','-monitor','none','-display','none',
          '-no-reboot','-serial','stdio','-kernel',kernel,'-initrd','seed.cpio' if case=='seed' else 'trial.gz',
          '-append','console=ttyAMA0 panic=1 loglevel=4 '+flags,
          '-drive','file=home.raw,if=none,format=raw,id=holder',
          '-device','virtio-blk-device,drive=holder,discard=off,write-zeroes=off']
    log=folder/(case+'.log')
    with log.open('wb') as out, sp.Popen(opts,cwd=folder,stdin=sp.PIPE,stdout=out,stderr=sp.STDOUT) as q:
        try:
            def send(line):
                # Pace writes to the emulated PL011's small receive FIFO.
                stream=line+b'\n'
                for pos in range(0,len(stream),6):
                    q.stdin.write(stream[pos:pos+6])
                    q.stdin.flush()
                    time.sleep(.08)
            if case=='seed':
                wait_for(q,log,b'LAB-SEEDED',50)
            else:
                wait_for(q,log,b'KIRIN INPUT',90)
                send(b'')
                if case=='system-compare':
                    wait_for(q,log,b'KIRIN RESULT - A PASS / Radio SIM / B PASS',180)
                    raw=log.read_bytes()
                    check(raw.count(b'Automatic console')==2 and b'ubuntu@kirin:~' not in raw and
                          raw.count(b'Package recovered.')==2 and b'KIRIN NET' not in raw.split(b'KIRIN CHECK A PASS')[0] and
                          raw.count(b'KIRIN NET - For wireless status')==1,'unexpected radio or console')
                elif case=='system-link':
                    wait_for(q,log,b'KIRIN LINK - Simulation ready.',135)
                    wait_for(q,log,b'ubuntu@kirin:~',20)
                    raw=log.read_bytes()
                    check(raw.index(b'Radio helper isolated')<raw.index(b'Copying to RAM') and
                          all(s in raw for s in (b'Data released.',b'Package recovered.',b'RAM TEST - NO files')),
                          'isolated rehearsal')
                    send(b'''python3 -c 'import socket;s=socket.socket(socket.AF_UNIX);s.connect("/run/kirin-radio");s.sendall(b"ping");assert s.recv(4)==b"pong"' && echo LINK-"PASSED"''')
                    wait_for(q,log,b'LINK-PASSED',15)
                    send(b'test ! -x /.kirin-ram && test "$(cat ~/proof.txt)" = 5827 && echo changed > ~/proof.txt && echo LAB-"PASSED"')
                    wait_for(q,log,b'LAB-PASSED',15)
                    send(b'exit')
                    wait_for(q,log,b'KIRIN TEST PASS - RAM closed. Offline only.',65)
                elif case=='system-rehearsal':
                    wait_for(q,log,b'KIRIN NET - For wireless status',135)
                    raw=log.read_bytes()
                    check(all(s in raw for s in (b'Data released.',b'Package recovered.',b'RAM TEST - NO files')),
                          'rehearsal')
                    send(b'test "$(cat ~/proof.txt)" = 5827 && echo changed > ~/proof.txt && echo LAB-"PASSED"')
                    wait_for(q,log,b'LAB-PASSED',15)
                    send(b'exit')
                    wait_for(q,log,b'KIRIN TEST PASS',60)
                elif case in ('system-write','system-read'):
                    ready=b'KIRIN LINK - Simulation ready' if linked else b'KIRIN NET - For wireless status'
                    wait_for(q,log,ready,135)
                    wait_for(q,log,b'ubuntu@kirin:~',20)
                    if b'Supervisor in RAM' in log.read_bytes():
                        raw=log.read_bytes()
                        check(raw.index(ready)<raw.index(b'ubuntu@kirin:~'),
                              'prompt before network startup finished')
                    if linked:
                        check(raw.index(b'Radio helper isolated')<raw.index(b'Supervisor in RAM'),'late radio')
                        send(b'''python3 -c 'import socket;s=socket.socket(socket.AF_UNIX);s.connect("/run/kirin-radio");s.sendall(b"ping");assert s.recv(4)==b"pong"' && echo LINK-"PASSED"''')
                        wait_for(q,log,b'LINK-PASSED',15)
                        if case=='system-read':
                            send(b'test "$(cat /etc/kirin/linked-v1)" = offline && echo PROOF-"READ"')
                            wait_for(q,log,b'PROOF-READ',12)
                    expected=b'installed' if case=='system-write' else b'recovered'
                    check(b'Package '+expected+b'.' in log.read_bytes(),'phase')
                    action=(b'echo 5827 > ~/proof.txt && touch /tmp/ram' if case=='system-write' else
                            b'test "$(cat ~/proof.txt)" = 5827 && test ! -e /tmp/ram')
                    send(b'test ! -x /.kirin-ram && test ! -r /etc/kirin/host && '+action+
                         b' && less --version | head -1 && ssh-keygen -lf /etc/kirin/host.pub && echo LAB-"PASSED"')
                    wait_for(q,log,b'LAB-PASSED',15)
                    send(b'exit')
                    wait_for(q,log,b'Storage safely closed',35)
                    if linked:
                        raw=log.read_bytes()
                        check(all(s in raw for s in (b'Session offline',b'system read only',b'home read only')),
                              'incomplete read-only transition')
                elif case in ('install','recheck'):
                    wait_for(q,log,b'KIRIN NET - For wireless status',60)
                    send(b'bash -x /tmp/check || echo LAB-"FAILED"')
                    wait_for(q,log,b'LAB-TOOLS-PASS',240)
                    send(b'exit')
                    wait_for(q,log,b'Storage safely closed',60)
                elif case in ('write','read'):
                    wait_for(q,log,b'KIRIN NET - For wireless status',60)
                    action = (b'printf "persist-42" > ~/proof && echo "temporary" > /tmp/transient'
                              if case=='write' else b'test "$(cat ~/proof)" = persist-42 && test ! -e /tmp/transient')
                    send(b'test "$(id -u)" = 1000 && test ! -x /run/kirin-private && '+action+b' && echo LAB-"PASSED"')
                    wait_for(q,log,b'LAB-PASSED',12)
                    send(b'exit')
                    wait_for(q,log,b'Storage safely closed',25)
                else:
                    expected={'suspend':b'swap not idle','dirty':b'unclean filesystem','wrong':b'filesystem identity'}[case.removeprefix('system-')]
                    prefix=b'KIRIN STOP: ValueError ' if case.startswith('system-') else b'KIRIN STOP: '
                    wait_for(q,log,prefix+expected,30)
                    check(b'KIRIN READY' not in log.read_bytes(),'unsafe grant')
            check(q.wait(timeout=30)==0 and b'Kernel panic' not in log.read_bytes(),'reboot')
        finally:
            if q.poll() is None:
                q.kill()
    print(case,kind,'passed',flush=True)


def main():
    with tempfile.TemporaryDirectory(dir=build.CACHE,prefix='home-lab-') as td:
        folder=Path(td)
        disk=folder/'home.raw'
        vm.create_disk(disk)
        (folder/'seed.cpio').write_bytes(seed())
        trial(folder,'seed')
        vm.fixture(disk,folder)
        def put(offset,value):
            with disk.open('r+b') as f:
                f.seek(offset)
                f.write(value)
        put(vm.SWAP_START+1036,uuid.UUID(SPEC['swap']).bytes)
        signature=vm.SWAP_START+4096-10
        put(signature,b'SWAPSPACE2')
        def untouched():
            with disk.open('rb') as f:
                a=f.read(vm.DATA_START)
                f.seek(vm.DATA_START+384*vm.MIB)
                return digest(a+f.read())
        original=untouched()
        image=home.base()
        extra=home.addon(SPEC)
        (folder/'trial.gz').write_bytes(image+extra)
        for case,kind in [('write','aws'),('read','generic')]:
            trial(folder,case,kind)
            check(untouched()==original,'writes outside data')
        check(b'protected data fixture\n' in disk.read_bytes(),'fixture missing')
        for case,offset,value in [('suspend',signature,b'S1SUSPEND\0'),('dirty',vm.DATA_START+1024+58,b'\0\0'),
                                  ('wrong',vm.DATA_START+1024+104,b'\0'*16)]:
            with disk.open('rb') as f:
                f.seek(offset)
                saved=f.read(len(value))
            put(offset,value)
            before=vm.disk_hash(disk)
            trial(folder,case)
            check(vm.disk_hash(disk)==before,'disk changed while refusing')
            put(offset,saved)
        home.CACHE.mkdir(exist_ok=True)
        (home.CACHE/'tested.json').write_text(json.dumps(dict(base=digest(image),lab_addon=digest(extra),
            persisted=True,refused=['suspend','dirty','wrong'],outside_data_unchanged=True),indent=2))


if __name__=='__main__':
    main()
