"""Check a split VM run: verified copy, fresh install up to session, and two full login/close cycles."""
import io
import re
import sys
import tarfile

from lab import l420_check as lab, l420_seed, build, noble_check, vm
from lab.build import check
from scripts.boot_archive import members
from trial import l420_build as native


def accept(name,copy,fresh,cycle):
    check(re.fullmatch(r'l420-[a-z0-9_]+',name) and len({copy,fresh,cycle})==3 and all(
        re.fullmatch(r'test[0-9]+',x) for x in (copy,fresh,cycle)),'fixture names')
    folder=build.CACHE/name
    check(folder.resolve().parent==build.CACHE.resolve() and not folder.is_symlink(),'fixture folder')
    cfg=l420_seed.spec(folder)
    base=native.system.home.base()
    entry,files=native.core(cfg,base)
    native.support(files)
    seed=folder/'seed.raw'
    vm.fixture(seed,folder,extra_data_mib=l420_seed.EXTRA)
    before=lab.guard(seed,cfg)

    def archive(stem):
        disk=folder/(stem+'.raw')
        vm.fixture(disk,folder,extra_data_mib=l420_seed.EXTRA)
        check(before==lab.guard(disk,cfg),'protected sectors')
        data=(folder/(stem+'.cpio')).read_bytes()
        check(data.startswith(base),'network base')
        parts=members(data[len(base):])[1]
        check(parts['noble-init'][1].split(b'grep -q linux,dummy-virt')[0].rstrip()==
              entry.split(b'    trap - EXIT')[0].rstrip(),'early init')
        with tarfile.open(fileobj=io.BytesIO(parts['system.tar'][1])) as src:
            return {n:src.extractfile(n).read() for n in src.getnames()}

    key='usr/local/sbin/kirin-system'
    copied=archive(copy)
    full=archive(fresh)
    cycles=archive(cycle)
    def copy_section(src):
        src=re.sub(rb"def create_password\(\):.*?(?=def install\(\):)",b"",src,flags=re.S)
        return src[src.index(b'def verified_source'):src.index(b"    for name in ('dev','proc'")].split(
            b"    raise ValueError('copy done')")[0].replace(b'    password = create_password()\n',b'')
    check(copy_section(copied[key])==copy_section(files[key][1]),'copy implementation')
    for k in ('etc/kirin/sources.json','etc/kirin/home.json','usr/local/sbin/kirin-home'):
        check(copied[k]==files[k][1],k)
    for k,(mode,expected) in files.items():
        if k=='radio.py':
            check(b'AF_UNIX' in cycles[k] and b'mock-reconnected' in cycles[k],'fake radio')
            continue
        if k=='setup.py':
            check(full[k].startswith(expected) and cycles[k].startswith(expected),'setup')
            continue
        if k==key:
            def normalize(raw):
                return re.sub(rb"    password = b'[a-z]{14}'",b'    password = create_password()',raw)
            check(normalize(full[k])==expected,'first installation')
            skipped=expected[:expected.index(b'    fs = os.statvfs(container)')]+expected[
                expected.index(b"    for name in ('dev','proc'"):]
            check(normalize(cycles[k])==skipped.replace(b'not os.path.lexists(partial)',b'partial.is_dir()'),
                  'same boot and closure')
            continue
        check(full[k]==cycles[k]==expected,k)

    def log(stem,*markers):
        raw=(folder/(stem+'.log')).read_bytes()
        check(all(marker.encode() in raw for marker in markers) and b'Kernel panic' not in raw and
              b'LAB-FAILED' not in raw,stem)
        return raw
    log(copy,'copy done','Storage safely closed')
    log(fresh+'-first_boot','Installing official desktop','Installed Ubuntu Desktop','L420-GUARDS',
        'NOBLE-SESSION ubuntu:GNOME','NOBLE-USER')
    for suffix in ('first_boot','readback'):
        stem=cycle+'-'+suffix
        raw=log(stem,'L420-GUARDS','NOBLE-SESSION ubuntu:GNOME','Type=x11','L420-KEYRING',
                'NOBLE-USER','NOBLE-POWERDOWN','Storage safely closed')
        check(b'KIRIN STOP' not in raw and b'Shutdown paused' not in raw,'shutdown error')
        if suffix=='readback':
            log(stem,'L420-AUTOCONNECT','L420-READBACK')
            check(b'Installing official desktop' not in raw,'unexpected reinstall')
        for shot in ('greeter','desktop'):
            check(noble_check.graphical((folder/(stem+'-'+shot+'.ppm')).read_bytes()),shot)
    (build.CACHE/'l420-tested.txt').write_text(native.signature(base))
    print('Split rehearsal accepted')


if __name__=='__main__':
    accept(*sys.argv[1:])
