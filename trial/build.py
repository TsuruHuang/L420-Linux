"""Build a RAM only Ubuntu 24.04 ARM64 trial and test it without any disks."""
from pathlib import Path
from hashlib import sha256
import gzip
import io
import json
import stat
import subprocess
import tarfile
import time
from lab import build as lab
from scripts import boot_archive, verify_inputs
from lab.build import check

HERE = Path(__file__).resolve().parent
CACHE = lab.CACHE.parent / 'p3'
NAME = "ubuntu-24.04-minimal-cloudimg-arm64-root.tar.xz"
SIGNER = 'D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81'
SHA = "5a13bd709bf2e17de4fc81da0c43f639b0fa9827a40aa8708f4f8e16c07c1c4e"
# Keep the exact bytes already installed available for verification and rollback.
OUTPUT = CACHE / "candidate"
IMAGE = OUTPUT / "kirin-ubuntu-ram.gz"
FLAGS = ('root=/dev/ram0 ro noresume kirin_ram_trial systemd.unit=kirin.target '
         'systemd.gpt_auto=0 fstab=no systemd.show_status=yes panic=20')
TERMINAL_FLAGS = FLAGS + ' kirin_terminal'
LAN_FLAGS = TERMINAL_FLAGS + ' kirin_ethernet'


def source():
    verify_inputs.check_signature(SIGNER, "p3/cloud.gpg", "p3/SHA256SUMS.gpg", "p3/SHA256SUMS")
    check(SHA + " *" + NAME in (CACHE / "SHA256SUMS").read_text().splitlines(), 'cloud manifest')
    check(sha256((CACHE / NAME).read_bytes()).hexdigest() == SHA, 'Ubuntu archive digest')
    return tarfile.open(CACHE / NAME)


def root(bootstrap=False):
    # Freeze the two scripts shipped inside the wired installer bootstrap. Later
    # remote/home experiments use the other versions in the trial directory.
    scripts = HERE/'bootstrap' if bootstrap else HERE
    buf = io.BytesIO()
    replacements = {
        'etc/fstab': b'# RAM trial only\n', 'etc/hostname': b'kirin\n', 'etc/machine-id': b'',
        'etc/cloud/cloud-init.disabled': b'', 'etc/systemd/system/kirin.target':
            b'[Unit]\nDescription=Ubuntu trial\nDefaultDependencies=no\nWants=kirin-console.service\n',
        'etc/systemd/system/kirin-console.service': (HERE/'kirin-console.service').read_bytes(),
        'usr/local/bin/kirin-console': (scripts/'console.sh').read_bytes(),
        'usr/local/sbin/kirin-init': (scripts/'terminal_init.py').read_bytes(),
        'usr/local/sbin/kirin-dns': (HERE/'dns.py').read_bytes(),
        'etc/resolv.conf': b'# DHCP in the optional Ethernet trial only\n',
        'etc/shells': b'/bin/bash\n/bin/sh\n',
    }
    added = {'etc/passwd': b'ubuntu:x:1000:1000:Ubuntu:/home/ubuntu:/bin/bash\n',
             'etc/group': b'ubuntu:x:1000:\n', 'etc/shadow': b'ubuntu:!:20000:0:99999:7:::\n',
             'etc/gshadow': b'ubuntu:!::\n'}
    with source() as src, tarfile.open(fileobj=buf, mode='w', format=tarfile.GNU_FORMAT) as dst:
        for m in src:
            path = m.name.removeprefix('./')
            if path in replacements or not path or path.startswith(('dev/', 'boot/', 'var/lib/cloud/', 'etc/ssh/ssh_host_')):
                continue
            check(not path.startswith('/') and '..' not in path.split('/'), 'archive paths')
            if path in added:
                content = src.extractfile(m).read()
                check(not any(l.startswith(b'ubuntu:') for l in content.splitlines()), 'existing user')
                if path in ('etc/passwd', 'etc/group'):
                    check(not any(l.split(b':')[2] == b'1000' for l in content.splitlines()), 'uid/gid')
                content = content.rstrip(b'\n') + b'\n' + added.pop(path)
                m.size = len(content)
                dst.addfile(m, io.BytesIO(content))
            elif m.isfile() or m.isdir() or m.issym() or m.islnk():
                dst.addfile(m, src.extractfile(m) if m.isfile() else None)
        check(not added, "missing local account files")
        for path, data in replacements.items():
            m = tarfile.TarInfo(path)
            m.size, m.mode = len(data), (0o755 if path == 'usr/local/sbin/kirin-dns' else 0o644)
            dst.addfile(m, io.BytesIO(data))
        m = tarfile.TarInfo('home/ubuntu')
        m.type, m.mode, m.uid, m.gid = tarfile.DIRTYPE, 0o700, 1000, 1000
        dst.addfile(m)
    return buf.getvalue()


def build(bootstrap=False):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    # Reuse verified Ubuntu runtime files only. No lab scripts, disk tools or VM kernel modules.
    trusted = json.loads((HERE.parent / 'evidence/phase2.json').read_text())['payloads']
    base = (lab.CACHE / 'aws.cpio').read_bytes()
    check(sha256(base).hexdigest() == trusted["aws.cpio"], "phase2 cpio mismatch")
    c = lab.Cpio()
    for d in ('bin sbin lib lib/aarch64-linux-gnu usr usr/bin usr/sbin usr/lib etc dev proc sys '
              'run tmp newroot').split():
        c.add(d, mode=stat.S_IFDIR | 0o755)
    allowed = {'bin/' + n for n in 'busybox sh cat mkdir grep sleep sed dash mount tar'.split()}
    allowed.add('sbin/switch_root')
    for name, (mode, content) in boot_archive.members(base)[1].items():
        if name.startswith(('lib/', 'usr/lib/')) or name in allowed:
            c.add(name, content, mode)
    check(allowed.issubset(c.names), 'missing early tools')
    c.add('init', (HERE/'early.sh').read_bytes())
    c.add('ubuntu.tar', root(bootstrap), stat.S_IFREG | 0o600)
    c.add('TRAILER!!!', mode=0)
    tmp = IMAGE.with_suffix('.part')
    with tmp.open('wb') as out, gzip.GzipFile(filename='', fileobj=out, mode='wb', compresslevel=3, mtime=0) as gz:
        gz.write(c.raw)
    tmp.replace(IMAGE)
    print("Trial bytes:", IMAGE.stat().st_size, flush=True)


def test_image(kind):
    fixture = (HERE.parent/'lab/dhcp-fixture.sh').read_bytes()
    entry = (HERE/'early.sh').read_bytes().replace(b'trap failed EXIT\n',b'trap failed EXIT\n'+fixture)
    extra = lab.Cpio()
    extra.add('lan-test',entry)
    extra.add('test-router.conf',b'interface eth1\nstart 192.0.2.20\nend 192.0.2.29\n'
              b'option subnet 255.255.255.0\noption router 192.0.2.1\noption dns 192.0.2.1\n'
              b'lease_file /tmp/leases\npidfile /tmp/test-router.pid\n')
    extra.add('TRAILER!!!', mode=0)
    out = OUTPUT / (kind + '-lab-only.gz')
    out.write_bytes(IMAGE.read_bytes() + gzip.compress(extra.raw,mtime=0))
    return out


def smoke(kind, unattended=False, wired=False):
    trusted = json.loads((HERE.parent / 'evidence/phase2.json').read_text())['payloads']
    kernel = lab.CACHE / (kind + '.kernel')
    check(sha256(kernel.read_bytes()).hexdigest() == trusted[kernel.name], "simulator kernel changed")
    cmd = [lab.QEMU, "-machine", "virt,gic-version=3", "-accel", "tcg", "-cpu", "max", "-smp", "2",
           "-m", "3072", "-display", "none", "-no-user-config", "-nodefaults", "-nic", "none",
           "-serial", "stdio", "-monitor", "none", "-no-reboot", "-kernel", kernel, "-initrd", IMAGE,
           "-append", "console=ttyAMA0 loglevel=4 " + (LAN_FLAGS if unattended else TERMINAL_FLAGS)]
    if wired:
        # Both virtual NICs connect only to each other, with no host or internet leg.
        i = cmd.index('-nic')
        cmd[i:i+2] = ['-netdev', 'hubport,id=pc,hubid=3', '-device', 'virtio-net-device,netdev=pc',
                      '-netdev', 'hubport,id=router,hubid=3', '-device', 'virtio-net-device,netdev=router']
        cmd[cmd.index('-initrd')+1] = test_image(kind)
        cmd[-1] = 'console=ttyAMA0 loglevel=4 ' + LAN_FLAGS + ' kirin_qemu_link rdinit=/lan-test'
    log = OUTPUT / (kind + ('-timeout.log' if unattended else '-lan.log' if wired else '-trial.log'))
    sent = False
    confirmed = False
    with log.open("wb") as out, subprocess.Popen(cmd, cwd=CACHE, stdout=out,
                                                stderr=subprocess.STDOUT, stdin=subprocess.PIPE) as p:
        try:
            for _ in range(800 if unattended else 360):
                if p.poll() is not None:
                    break
                if not unattended and not confirmed and b'KIRIN INPUT' in log.read_bytes():
                    p.stdin.write(b'\n')
                    p.stdin.flush()
                    confirmed = True
                if not sent and b'ubuntu@kirin:' in log.read_bytes():
                    for line in (b"python3 -c 'import os;print(700+os.getuid())'\n", b"id -u\n", b"exit\n"):
                        for pos in range(0, len(line), 4):
                            p.stdin.write(line[pos:pos+4])
                            p.stdin.flush()
                            time.sleep(.08)
                        time.sleep(.8)
                    sent = True
                time.sleep(.25)
            else:
                raise TimeoutError(kind)
        finally:
            if p.poll() is None:
                p.kill()
    trace = log.read_bytes().replace(b'\r', b'').replace(b'\x1b[?2004l', b'')
    if unattended:
        check(not sent and not confirmed and p.returncode == 0 and b'No keyboard confirmation.' in trace
              and b'No unique supported adapter. Offline.' in trace
              and b'KIRIN READY' not in trace and b'Returning to the boot menu.' in trace
              and b'Kernel panic' not in trace, 'check timeout rollback')
        return {'kernel': lab.KERNELS[kind], 'no_input_reboot': True, 'no_adapter_local_fallback': True,
                'log_sha256': sha256(log.read_bytes()).hexdigest()}
    check(sent and confirmed and p.returncode == 0 and b'KIRIN READY' in trace and b'\n1700\n' in trace
          and b'PID 1: python3' in trace and b'Session ended: 0' in trace
          and b'\n1000\n' in trace and b'Kernel panic' not in trace, f"see {log.name}")
    if wired:
        check(b'KIRIN LAN - IPv4 and default route ready' in trace and b'Test gateway and resolver verified' in trace,
              'DHCP not verified')
    return {'kernel': lab.KERNELS[kind], 'serial_console': True, 'python_as_uid': 1000,
            'isolated_dhcp_and_route': wired,
            'returncode': p.returncode, 'log_sha256': sha256(log.read_bytes()).hexdigest()}


if __name__ == '__main__':
    from concurrent.futures import ThreadPoolExecutor
    build()
    with ThreadPoolExecutor(max_workers=2) as pool:
        timeout = pool.submit(smoke, 'generic', True)
        report = {'cloud_archive': NAME, 'signer': SIGNER, 'archive_sha256': SHA,
                  'image_sha256': sha256(IMAGE.read_bytes()).hexdigest(), 'size': IMAGE.stat().st_size,
                  'simulations': [smoke(k, wired=True) for k in ('generic', 'aws')],
                  'timeout_check': timeout.result()}
    (OUTPUT/'tested.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf8', newline='\n')
    print(report)
