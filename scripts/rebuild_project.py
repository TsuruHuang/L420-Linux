"""Offline build worker. Run through python -m scripts.rebuild on Windows."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from lab import build, factory_jammy, factory_network, jammy_apt, jammy_export, run
from scripts import factory_media, factory_release as release
from scripts.rebuild import (ROOT, REF, LOCKS, check, digest, evidence, path_in, regular, verify)
from trial import build as trial

WORK = REF/'rebuild'
DESKTOP = WORK/'desktop.json'
INSTALL = WORK/'install.json'
RAM = WORK/'ram.json'
LAB = WORK/'lab.json'
JAMMY = REF/'jammy'


def save(path, obj):
    check(path.parent == WORK and path.resolve() == path, 'unexpected report path')
    with path.open('x', encoding='utf8', newline='\n') as out:
        json.dump(obj, out, indent=2, sort_keys=True)
        out.write('\n')


def report(path):
    regular(path)
    return json.loads(path.read_bytes())


def verify_tools():
    tools = evidence('rebuild-tools')
    base = build.CACHE
    names = {'qemu/'+p.name for p in (base/'qemu').iterdir()}
    check(names == {n for n in tools if n.startswith('qemu/')}, 'unexpected QEMU folder')
    for name, spec in tools.items():
        verify(path_in(base, name), spec)
    # Windows searches the directory of the executable for DLLs.
    check({p.name.lower() for p in base.iterdir() if p.suffix.lower() == '.dll'} == {'7z.dll'},
          'unexpected DLL in tool directory')


def verify_lab():
    phase = evidence('phase2')
    verify_tools()
    for name, expected in dict(phase['payloads'], **{'inputs.json': phase['inputs_sha256']}).items():
        path = path_in(build.CACHE, name)
        regular(path)
        check(digest(path) == expected, 'simulator input: '+name)


def simulator():
    base = build.CACHE
    files = [*evidence('phase2')['payloads'], 'inputs.json', '7z.exe', '7z.dll', 'qemu']
    if not any(os.path.lexists(base/name) for name in files):
        check(not any(p.suffix.lower() == '.dll' for p in base.iterdir()), 'unexpected DLL')
        build.build(build.prepare_locked)
    verify_lab()
    if LAB.exists():
        old = report(LAB)
        check(old['passed'] == len(run.RESULTS) and old['inputs'] == LOCKS, 'previous simulator report')
        return
    folder = run.run_suite()
    data = report(folder/'report.json')
    check(data['passed'] == len(run.RESULTS) and data['arm64_qemu_only'], 'simulation suite')
    save(LAB, {'inputs': LOCKS, 'report': folder.name, 'passed': data['passed']})


def bootstrap():
    verify_lab()
    spec = factory_media.inventory()[trial.IMAGE.name]
    if RAM.exists():
        check(report(RAM)['sha256'] == spec[1], 'previous bootstrap report')
        verify(trial.IMAGE, spec)
        return
    check(trial.OUTPUT.resolve() == trial.OUTPUT and not os.path.lexists(trial.OUTPUT),
          'use a clean source tree, refusing to replace p3/candidate')
    trial.build(bootstrap=True)
    verify(trial.IMAGE, spec)
    with ThreadPoolExecutor(2) as pool:
        timeout = pool.submit(trial.smoke, 'generic', True)
        tests = [trial.smoke(k, wired=True) for k in ('generic', 'aws')] + [timeout.result()]
    save(RAM, {'sha256': spec[1], 'bytes': spec[0], 'tests': tests})


def audit_install(log, record):
    lines = log.replace('\r', '').splitlines()
    for marker in ('UNPACK', 'INSTALL', 'AUDIT-OK', 'INSTALLED', 'BUILD-CLEAN'):
        check('JAMMY-'+marker in lines, 'incomplete install: '+marker)
    check('LAB-FAILED' not in log and 'Kernel panic' not in log
          and str(record['installed_before_tree']) in lines, 'Jammy package audit')
    for pkg, version in record['versions'].items():
        check(any(row.split() in ([pkg, version], [pkg+':arm64', version]) for row in lines), 'Jammy version: '+pkg)


def record_install(folder):
    check(folder.resolve() == folder and folder.parent == JAMMY
          and re.fullmatch(r'build-[a-z0-9_]{8}', folder.name), 'installation folder')
    record = evidence('jammy-apt')
    audit_install((folder/'console.log').read_text('utf8', errors='replace'), record)
    for name, field in [('packages.tar', 'packages_tar_sha256'), ('base.tar', 'base_tar_with_lists_sha256')]:
        check(digest(path_in(folder, name)) == record[field], 'staging media changed')
    disk = path_in(folder, 'target.raw')
    regular(disk)
    check(disk.stat().st_size == 9 << 30 and disk.stat().st_nlink == 1, 'installation disk')
    save(INSTALL, {'folder': folder.name, 'raw': [disk.stat().st_size, digest(disk)],
                   'packages': record['installed_before_tree'], 'inputs': LOCKS})


def desktop():
    verify_lab()
    if DESKTOP.exists():
        desktop_info()
        return
    if not INSTALL.exists():
        check(shutil.disk_usage(REF).free > 67 << 30, 'allow at least 68 GiB free on NTFS')
        folder = jammy_apt.install_packages(evidence('jammy-lock'), evidence('jammy-apt'))
        record_install(folder)
    data = report(INSTALL)
    check(data['inputs'] == LOCKS and re.fullmatch(r'build-[a-z0-9_]{8}', data['folder']), 'installation proof')
    disk = path_in(JAMMY, data['folder']+'/target.raw')
    verify(disk, data['raw'])
    dest = jammy_export.export_disk(disk)
    save(DESKTOP, {'folder': dest.parent.name, 'image': [dest.stat().st_size, digest(dest)],
                   'inputs': LOCKS, 'install': digest(INSTALL)})


def desktop_info():
    data = report(DESKTOP)
    check(data['inputs'] == LOCKS and data['install'] == digest(INSTALL)
          and re.fullmatch(r'export-[a-z0-9_]{8}', data['folder']), 'invalid export record')
    image = path_in(JAMMY, data['folder']+'/jammy.squashfs')
    size, sha = data['image']
    check(512 << 20 < size < 4 << 30 and size % 4096 == 0 and re.fullmatch('[a-f0-9]{64}', sha),
          'invalid SquashFS identity')
    verify(image, (size, sha))
    return image, (size, sha)


def validate():
    verify_lab()
    check(report(LAB)['passed'] == len(run.RESULTS), 'run lab first')
    check(report(RAM)['sha256'] == factory_media.inventory()[trial.IMAGE.name][1], 'run ram first')
    image, spec = desktop_info()
    factory_network.run(image, spec)
    factory_jammy.run(image, spec)
    return image, spec


def export_profile(repo, spec):
    """Only the reviewed export accepts the new desktop. Keep release pins untouched."""
    release.sources(repo)
    old = factory_media.inventory()
    check(tuple(old[factory_media.JAMMY]) == factory_jammy.ORIGINAL, 'release identity')
    size, sha = spec
    check(type(size) is int and 512 << 20 < size < 4 << 30 and size % 4096 == 0
          and re.fullmatch('[a-f0-9]{64}', sha), 'invalid local desktop')
    new = {**old, factory_media.JAMMY: (size, sha)}
    version = release.VERSION+'+local.'+sha[:12]

    def change(name, before, after):
        path = repo/name
        text = path.read_text('utf8')
        check(text.count(before) == 1, 'unexpected template: '+name)
        path.write_text(text.replace(before, after), encoding='utf8', newline='\n')

    n, h = old[factory_media.JAMMY]
    change('scripts/factory_kit.py', f"MEDIA=({n},'{h}')", f"MEDIA=({size},'{sha}')")
    change('scripts/factory_version.py', repr(release.VERSION), repr(version))
    change('docs/portable-start.txt', 'L420D    '+release.VERSION, 'L420D    '+version)
    (repo/'MEDIA.json').write_text(json.dumps(new, sort_keys=True, indent=2)+'\n',
                                   encoding='ascii', newline='\n')
    notice = ('# '+version+' 本地重建测试版\n\n本包使用重新组装的桌面系统，未做实机安装验收。'
              '下列说明记录原版。已有第八分区的设备禁止再次新装。\n\n')
    for name in ('README.md', 'RELEASE.md'):
        path = repo/name
        path.write_text(notice+path.read_text('utf8'), encoding='utf8', newline='\n')
    release.check_tree(repo)
    return version, new


def package(image, spec):
    # No user-selected image or digest on the CLI.
    check((image, spec) == desktop_info(), 'unexpected desktop input')
    output = WORK/('kit-'+spec[1][:12])
    check(not os.path.lexists(output), 'local kit already exists')
    with tempfile.TemporaryDirectory(dir=REF, prefix='pack-') as tmp:
        job = Path(tmp)
        inputs = job/'media'
        inputs.mkdir()
        result = job/'ready'
        repo = result/'repository'
        version, inventory = export_profile(repo, spec)
        for name, pin in inventory.items():
            file = {factory_media.JAMMY: image, factory_media.RAM: trial.IMAGE}.get(name, REF/'offline-net'/name)
            verify(file, pin)
            os.link(file, inputs/name)
        clean = job/'compile'
        shutil.copytree(repo, clean)
        # The rebuild launcher has already installed the hash-checked, offline wheel set.
        subprocess.run([sys.executable, '-B', '-E', '-s', '-X', 'utf8', '-m', 'scripts.factory_portable',
                        clean/'references/portable', '--source', inputs], check=True, cwd=clean)
        archive = clean/'references/portable'/(release.product.NAME+'.zip')
        release.assemble(result, archive, version=version, inventory=inventory)
        (result/'github-release.md').rename(result/'LOCAL-BUILD.md')
        result.rename(output)
    print('Self-checked local kit:', output, flush=True)


def main(step):
    check(WORK.resolve() == WORK and ROOT == Path.cwd() and sys.platform == 'win32',
          'run the Windows build launcher in a fresh source directory')
    WORK.mkdir(exist_ok=True)
    if step in ('lab', 'all'):
        simulator()
    if step in ('ram', 'all'):
        bootstrap()
    if step in ('desktop', 'all'):
        desktop()
    if step == 'session':
        from lab import jammy_persistent
        verify_lab()
        desktop_info()
        data = report(INSTALL)
        check(data['inputs'] == LOCKS and re.fullmatch(r'build-[a-z0-9_]{8}', data['folder']), 'session source')
        disk = path_in(JAMMY, data['folder']+'/target.raw')
        verify(disk, data['raw'])
        jammy_persistent.run(disk.parent)
    if step in ('check', 'package', 'all'):
        image, spec = validate()
        if step != 'check':
            package(image, spec)


if __name__ == '__main__':
    main(sys.argv[1])
