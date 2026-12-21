"""Offline worker. Assembled with the enrolled session guards, never a CLI."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

SIZE = 48 << 30


def progress(message):
    print('KIRIN', message, flush=True)


def media_check():
    check(source.is_mount() and os.statvfs(source).f_flag & os.ST_RDONLY and
          'VERSION_ID="22.04"' in (source/'usr/lib/os-release').read_text().splitlines()
          and not any((source/'home').iterdir()) and not (source/'etc/machine-id').exists(),
          'clean read-only Jammy media')
    check(hashlib.sha256((kit/'plan.json').read_bytes()).hexdigest()==info['manifest'] and
          hashlib.sha256((kit/'profile.py').read_bytes()).hexdigest()==info['profile'],'install plan')
    check(hashlib.sha256((kit/'kssh').read_bytes()).hexdigest()==info['kssh'],'management helper')
    release=json.loads((kit/'plan.json').read_bytes())
    check(set(release['packages'])=={'desktop','device','wifi','sound','bluetooth','clock','usb'},
          'incomplete release')
    for name,sha in release['packages'].items():
        check(hashlib.sha256((kit/(name+'.deb')).read_bytes()).hexdigest()==sha, name)


def split():
    old,new=info['old'],info['new']
    before=table()
    check(hashlib.sha256(before).hexdigest()==info['table'] and plan(before,blocks,old,SIZE)==new,
          'disk changed or already installed')
    idle(old)
    media_check()
    filesystem(data,old[4][1],info['data_id'])
    with data.open('rb',buffering=0) as dev:
        dev.seek(1024+44)
        mounted_at_time,=struct.unpack('<I',dev.read(4))
    check(time.time()>max(1577836800,mounted_at_time),'check clock before resizing')
    required=new[4][1]//8
    def proposal():
        return request(call('sfdisk','--dump',diskname).decode(),diskname,old,new,info['guid'])
    script=proposal()
    try:
        call(*flags(diskname,True),stdin=script)
    finally:
        protect()
    idle(old)
    check(table()==before,'preview altered GPT')
    with write_access(5,old):
        # Jammy resize2fs opens the device for writing even for the -P estimate.
        # Keep that open inside the authorized Data-only window, after backup.
        estimate=call('resize2fs','-P',str(data),limit=1800).split()
        check(estimate and estimate[-1].isdigit() and
              0<int(estimate[-1])<required-(16<<18),'Data reserve')
        check(table()==before,'GPT changed before shrink')
        progress('shrink unmounted Data')
        call('e2fsck','-fp',str(data),limit=1800)
        call('resize2fs',str(data),str(required),limit=7200)
    idle(old)
    filesystem(data,new[4][1],info['data_id'])
    check(table()==before and proposal()==script,'GPT changed')
    progress('append slot 8')
    with write_access(0,old):
        check(table()==before,'GPT changed')
        call(*flags(diskname,False),stdin=script,limit=300)
    idle(new)
    compare_tables(before,table(),new,info['guid'])
    filesystem(data,new[4][1],info['data_id'])
    return before


@contextlib.contextmanager
def mounted_at(path, *args):
    check(path.resolve()==path and path.is_dir() and not path.is_mount(),'mountpoint')
    call('mount',*args,str(path))
    try:
        yield
    finally:
        call('umount',str(path))


def configure(action):
    with contextlib.ExitStack() as ctx:
        for name in ('dev','proc','sys'):
            ctx.enter_context(mounted_at(target/name,'--bind','/'+name))
        ctx.enter_context(mounted_at(target/'run','--bind',str(kit)))
        call('chroot',str(target),'/usr/bin/python3','-ISBu','/run/profile.py',action,limit=600)


def populate():
    before=split()
    new=info['new']
    device=diskname+'8'
    progress('create Ubuntu filesystem')
    check(int(call('blockdev','--getsize64',device))==SIZE and
          not call('wipefs','--noheadings','--output','TYPE',device).strip(),'unexpected signature')
    with write_access(8,new):
        compare_tables(before,table(),new,info['guid'])
        call('mke2fs','-q','-t','ext4','-U',info['volume'],'-b','4096','-m','5','-i','32768',
             '-J','size=128','-E','nodiscard,lazy_itable_init=1,lazy_journal_init=0',device,limit=900)
        with mounted_at(target,'-t','ext4','-o','noatime,errors=remount-ro',device):
            check(target.stat().st_dev==Path(device).stat().st_rdev,'wrong Ubuntu mount')
            progress('copy GNOME desktop')
            call('bash','-o','pipefail','-ec',
                 'tar --one-file-system --numeric-owner --acls --xattrs -C "$1" -cf - . | '
                 'tar --numeric-owner --acls --xattrs --xattrs-include="*" -C "$2" -xpf -',
                 'copy',str(source),str(target),limit=1800)
            for name in ('proc','var/lib/snapd/void'):
                a,b=(p.joinpath(name).stat() for p in (source,target))
                check((a.st_uid,a.st_gid,a.st_mode)==(b.st_uid,b.st_gid,b.st_mode),name)
            progress('install seven modules and create locked account')
            configure('install')
            dest=target/'usr/local/bin/kssh'
            with dest.open('xb') as out:
                out.write((kit/'kssh').read_bytes())
                os.fchmod(out.fileno(),0o755)
            call('chroot',str(target),'dash','-n','/usr/local/bin/kssh')
    idle(new)
    filesystem(device,new[7][1],info['volume'])
    with mounted_at(target,'-t','ext4','-o','ro,noload',device):
        configure('verify')
        check(hashlib.sha256((target/'usr/local/bin/kssh').read_bytes()).hexdigest()==info['kssh'],'kssh')
    compare_tables(before,table(),new,info['guid'])
    idle(new)
    # Publish the boot permit only after unmount + read-only verification.
    with write_access(8,new):
        compare_tables(before,table(),new,info['guid'])
        with mounted_at(target,'-t','ext4','-o','rw,noatime,errors=remount-ro',device):
            with (target/'etc/kirin/factory-ready').open('xb') as out:
                out.write(info['volume'].encode())
                out.flush()
                os.fsync(out.fileno())
    idle(new)
    filesystem(device,new[7][1],info['volume'])
    progress('offline verification complete')
