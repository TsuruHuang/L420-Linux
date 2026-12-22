"""Two ARM64 Workspace boots, temporary synthetic storage, no NIC or host filesystem."""
import json
import tempfile
import uuid
from pathlib import Path

from lab import build, vm, home_check
from trial import home_build as home
from scripts import toolkit
from scripts.collect import digest


def overlay(install, sha):
    c = build.Cpio()
    script = 'set -eu\n'
    if install:
        c.add('tools.tar', toolkit.BUNDLE.read_bytes())
        script += '(\n' + toolkit.installer(sha) + ')\n'
    script += toolkit.SMOKE
    script += 'cd /home/ubuntu\n'
    if install:
        script += 'cp -a "$HOME/demo" sample\nsync -f sample\n'
    script += 'test "$(git -C sample show HEAD:demo.py | python3)" = 42\necho LAB-TOOLS-PASS\n'
    c.add('tools-check', script.encode())
    early = (home.HERE/'early.sh').read_bytes()
    anchor = b'test -x /newroot/sbin/init'
    build.check(early.count(anchor)==1, 'early hook')
    injected = b"""tar --numeric-owner -xpf /network.tar -C /newroot
tar --numeric-owner -xpf /home.tar -C /newroot
cat /tools-check > /newroot/tmp/check
"""
    if install:
        injected += b"cat /tools.tar > /newroot/tmp/tools.tar\nsed -i '1a set -- /tmp/tools.tar' /newroot/tmp/check\n"
    c.add('tools-lab', early.replace(anchor, injected + anchor))
    c.add('TRAILER!!!', mode=0)
    return bytes(c.raw)


def main():
    report = toolkit.stage()
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='tools-lab-') as tmp:
        folder = Path(tmp)
        disk = folder/'home.raw'
        parts = vm.create_disk(disk, extra_data_mib=1024)
        spec = dict(home_check.SPEC, size=1024*vm.MIB, parts=[[s*2048,n*2048] for _,s,n in parts])
        (folder/'seed.cpio').write_bytes(home_check.seed(1024))
        home_check.trial(folder, 'seed', extra_data_mib=1024)
        vm.fixture(disk,folder,extra_data_mib=1024)
        swap = parts[6][1]*vm.MIB
        with disk.open('r+b') as f:
            f.seek(swap+1036)
            f.write(uuid.UUID(spec['swap']).bytes)
            f.seek(swap+4096-10)
            f.write(b'SWAPSPACE2')
        def outside():
            with disk.open('rb') as f:
                prefix = f.read(vm.DATA_START)
                f.seek(parts[5][1]*vm.MIB)
                return digest(prefix+f.read())
        before = outside()
        base = home.base() + home.addon(spec)
        for case, kernel in [('install','aws'), ('recheck','generic')]:
            with (folder/'trial.gz').open('wb') as out:
                out.write(base)
                out.write(bytes(-len(base) % 4))
                out.write(overlay(case=='install', report['sha256']))
            home_check.trial(folder, case, kernel, extra_data_mib=1024)
            build.check(before==outside(), 'changed outside synthetic Data')
            log = (folder/(case+'.log')).read_bytes()
            for expected in [b'git version 2.43.0', b'codex-cli 0.178.0', b'KIRIN-TOOLS-PASS']:
                build.check(expected in log, str(expected))
            report[case] = build.KERNELS[kernel]
    report['installer_sha256'] = digest(toolkit.installer(report['sha256']).encode())
    report['smoke_sha256'] = digest(toolkit.SMOKE.encode())
    (toolkit.CACHE/'tested.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')


if __name__=='__main__':
    main()
