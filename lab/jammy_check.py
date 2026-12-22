"""Diskless, network-free Jammy probe rehearsal and VM-only negative controls."""
import gzip
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

from lab import build, l420_spawn_check as spawn, noble_check, remote
from lab.build import check
from scripts.jammy_media import ROOT
from trial import jammy_watch as jammy
from trial.system_build import replace


def overlay(case):
    if case == 'normal':
        return b''
    files = jammy.observer()
    c = build.Cpio()
    if case == 'trace':
        probe = replace(files['watch.py'], b'    if not os.fork():', spawn.START + b'    if not os.fork():')
        probe = replace(probe, b'    if not disposable():', spawn.REPORT + b'    if not disposable():')
        compile(probe, 'vm-only', 'exec')
        c.add('watch.py', probe)
    else:
        command = {'waiting': b'/usr/bin/sleep 300', 'failed': b'/usr/bin/false'}[case]
        c.add('watch.service', replace(files['watch.service'], b'/usr/bin/touch /run/child-ok', command))
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, mtime=0)


def validate(case, raw):
    check(b'JAMMY seconds' in raw and b'KIRIN RAM ONLY' in raw, 'observer')
    markers = [line.split()[2] for line in raw.splitlines() if line.startswith(b'KIRIN CHILD ')]
    check(markers == ([b'STARTED'] if case in ('normal', 'trace') else [b'WAITING']*2), case)
    if case == 'waiting':
        check(raw.count(b' 1 sleep S ') >= 2, 'service still running')
    if case == 'failed':
        check(b'kirin-console.service: Failed' in raw or b'Failed to start Ubuntu first service' in raw,
              'explicit failure')
    if case == 'trace':
        check([line for line in raw.splitlines() if line.startswith((b'GUEST-PARENT', b'GUEST-HANDLE',
              b'GUEST-PATH'))] == [b'GUEST-PARENT systemd', b'GUEST-PATH /usr/bin/touch'], 'exec sequence')
        for name in ('systemd', 'libc6'):
            check(f'GUEST-PACKAGE {name} {jammy.VERSIONS[name]}'.encode() in raw, name)


def run_case(folder, blob, case):
    initrd = folder/'init.gz'
    initrd.write_bytes(blob + overlay(case))
    args = [build.QEMU, '-machine', 'virt,gic-version=3', '-accel', 'tcg', '-cpu', 'max',
            '-smp', '2', '-m', '3072', '-no-user-config', '-nodefaults', '-nic', 'none',
            '-monitor', 'none', '-display', 'none', '-no-reboot', '-serial', 'stdio',
            '-kernel', build.CACHE/'generic.kernel', '-initrd', initrd, '-append',
            'console=ttyAMA0 loglevel=4 ' + jammy.FLAGS]
    log = folder/'console.log'
    print('Case', case, flush=True)
    with log.open('wb') as out, subprocess.Popen(args, cwd=folder, stdin=subprocess.PIPE,
                                                 stdout=out, stderr=out) as vm:
        try:
            remote.wait_for(vm, log, b'KIRIN RAM ONLY', 150)
            raw = log.read_bytes().replace(b'\r', b'')
            print(raw[-850:].decode(errors='replace'), flush=True)
            validate(case, raw)
            check(vm.poll() is None, 'unexpected exit')
            vm.stdin.write(b'\n')
            vm.stdin.flush()
            check(vm.wait(timeout=20) == 0 and b'RAM return' in log.read_bytes(), 'independent return')
        finally:
            if vm.poll() is None:
                vm.kill()


def run():
    noble_check.verified_assets()
    blob = jammy.image()
    signature = sha256(jammy.FLAGS.encode() + blob).hexdigest()
    print('Jammy bytes', len(blob), 'flags + image', signature, flush=True)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='vm-') as tmp:
        for case in ('normal', 'trace', 'waiting', 'failed'):
            run_case(Path(tmp), blob, case)
    (ROOT/'watch-verified.txt').write_text(signature, encoding='ascii')
    print('All four cases returned.')


if __name__ == '__main__':
    run()
