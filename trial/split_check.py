"""Shared preconditions. Runs only inside the manually started maintenance desktop."""
import base64
import contextlib
import ctypes
import shutil
import signal
import stat
import tempfile
import time

work=Path('/run/kirin-root-v1')
stage=work/'jammy.ext4'
diskname='/dev/sdd'
newdev=Path(diskname+'8')
boot=work/'boot'
menu=boot/'grub/custom.cfg'
assets={name:base64.b64decode(raw,validate=True) for name,raw in info['assets'].items()}
addons={k:v for k,v in assets.items() if k not in ('interim','final')}
checker=Path('/usr/local/lib/kirin-check-grub-v1')
phase='preconditions'


def call(*args, stdin=None, limit=120):
    p=subprocess.run(args,input=stdin if stdin is not None else b'',capture_output=True,timeout=limit)
    if p.returncode and args[0]=='sfdisk' and b'device already locked' in p.stderr:
        raise SystemExit('disk busy')
    check(p.returncode==0, Path(args[0]).name+' failed '+str(p.returncode))
    return p.stdout


def protect():
    # A kernel partition rescan can recreate the nodes and drop BLKROSET.
    # Wait for udev and reapply the maintenance policy before any further check.
    for attempt in range(4):
        time.sleep(1)
        call('udevadm','settle','--timeout=30')
        call('blockdev','--setro',diskname)
        children=sorted(disk.glob('sdd[0-9]*'))
        if len(children) not in (7,8):
            continue
        for node in children:
            if (node/'ro').read_text().strip()!='1':
                call('blockdev','--setro','/dev/'+node.name)
        time.sleep(.5)
        if children==sorted(disk.glob('sdd[0-9]*')) and all((p/'ro').read_text().strip()=='1'
                                                         for p in [disk,*children]):
            return
    raise SystemExit('write protection')


def setup():
    global phase
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
    os.umask(0o077)
    offline()
    check(Path('/proc/sys/kernel/random/boot_id').read_text().strip()==info['ram'],'maintenance session')
    check(work.resolve()==work and work.stat().st_uid==0 and stat.S_IMODE(work.stat().st_mode)==0o700,
          'private directory')
    check(call('findmnt','-nro','FSTYPE','-T',str(work)).strip()==b'tmpfs','not RAM')
    check(ctypes.CDLL(None).unshare(0x20000)==0,'namespace')
    call('mount','--make-rprivate','/')
    check(str(uuid.UUID(info['guid']))==info['guid'] and len(addons)==5,'candidate')
    check(all(re.fullmatch(r'kirin-[a-z0-9-]+\.gz',k) for k in addons),'addon')
    check(set(info['keep']).isdisjoint(addons),'overlap')
    check(int(Path('/sys/class/power_supply/BAT0/capacity').read_text())>=65
          if Path('/sys/class/power_supply/BAT0/capacity').exists()
          else any(int(p.read_text())>=65 for p in Path('/sys/class/power_supply').glob('*/capacity')),
          'battery low')


def filehash(path):
    h=hashlib.sha256()
    check(path.is_file() and not path.is_symlink(),'file')
    with path.open('rb') as src:
        while buf:=src.read(4<<20):
            h.update(buf)
    return h.hexdigest()


def verify_original():
    check(boot.is_mount() and boot.stat().st_dev==Path('/dev/sdd2').stat().st_rdev,'wrong boot')
    check(menu.parent.resolve()==menu.parent and menu.parent.stat().st_uid==0
          and not menu.parent.stat().st_mode&0o022,'boot permissions')
    for name,h in info['keep'].items():
        check(Path(name).name==name and filehash(boot/name)==h,'shared boot files')
    with mounted('/dev/sdd1',work/'target',kind='vfat') as efi:
        for path,meta in info['stock'].items():
            src=efi/Path(path).relative_to('/boot/efi') if path.startswith('/boot/efi/') else boot/Path(path).relative_to('/boot')
            check(src.resolve()==src and filehash(src)==meta['sha256'],'factory files')


@contextlib.contextmanager
def mounted(device, target, kind='ext4', write=False):
    check(str(device) in ('/dev/sdd1','/dev/sdd2','/dev/sdd3','/dev/sdd5','/dev/sdd8')
          and (not write or str(device)=='/dev/sdd2'),'mount scope')
    check(target.parent==work and target.resolve()==target and not target.is_mount()
          and target.is_dir() and not any(target.iterdir()),'mountpoint')
    options='rw,errors=remount-ro' if write else ('ro,noload' if kind=='ext4' else 'ro')
    call('mount','-t',kind,'-o',options+',noexec,nosuid,nodev,noatime',str(device),str(target))
    try:
        check(target.stat().st_dev==Path(device).stat().st_rdev and
              bool(os.statvfs(target).f_flag & os.ST_RDONLY)!=write,'mount')
        yield target
    finally:
        call('umount',str(target))


def grub_check(raw):
    check(len(raw)<8192 and b'resume=' not in raw and b' noresume ' in raw, 'unsafe menu')
    call(str(checker),stdin=raw,limit=20)


def check_data():
    with mounted('/dev/sdd5',work/'data') as outer:
        parent=outer/'root'
        check(parent.resolve()==parent and parent.stat().st_ino==info['anchor'],'anchor')
        for name in ('system','home'):
            path=parent/'.kirin-ubuntu-v1'/(name+'.img')
            check(path.resolve()==path and path.is_file() and path.stat().st_nlink==1
                  and path.stat().st_blocks*512>=path.stat().st_size,'old volume')
            call('e2fsck','-fn',str(path),limit=360)
        check((parent/'.kirin-jammy-home-v1/ubuntu').is_dir() and
              (parent/'.kirin-jammy-ram/jammy.squashfs').is_file(),'Daily files')


def prepare():
    global phase
    phase='RAM root'
    st=stage.lstat()
    check(stage.resolve()==stage and stat.S_ISREG(st.st_mode) and st.st_uid==0 and
          st.st_dev==work.stat().st_dev and st.st_nlink==1 and st.st_ino==info['stage_inode']
          and stat.S_IMODE(st.st_mode)==0o600 and st.st_size==96<<30 and not call('losetup','-j',str(stage)),
          'staging file')
    call('e2fsck','-fn',str(stage),limit=360)
    check(call('blkid','-p','-s','UUID','-o','value',str(stage)).decode().strip()==info['volume'],'root UUID')
    phase='check original volumes'
    check_data()
    phase='original boot'
    with mounted('/dev/sdd2',boot):
        verify_original()
        check(filehash(menu)==info['before'] and assets['interim'].startswith(menu.read_bytes()),'old menu')
        check(all(not os.path.lexists(boot/name) for name in addons),'new files already exist')
        check(shutil.disk_usage(boot).free>512*1024**2+sum(map(len,addons.values())),'boot space')
    phase='syntax'
    # Use the original GRUB's own syntax checker in this RAM session only.
    with mounted('/dev/sdd3',work/'target') as uos:
        tool=uos/'usr/bin/grub-script-check'
        check(tool.resolve()==tool and tool.stat().st_uid==0 and not tool.stat().st_mode&0o022,
              'checker')
        check(checker.parent.resolve()==checker.parent and checker.parent.stat().st_uid==0
              and not checker.parent.stat().st_mode&0o022,'checker path')
        if not os.path.lexists(checker):
            with checker.open('xb') as out:
                out.write(tool.read_bytes())
                os.fchmod(out.fileno(),0o700)
        check(checker.resolve()==checker and checker.stat().st_uid==0 and
              checker.stat().st_nlink==1 and filehash(checker)==filehash(tool),'checker changed')
    grub_check(assets['interim'])
    grub_check(assets['final'])
    print('KIRIN old volumes, factory files and GRUB syntax verified')
    phase='partition preview'
    dump=call('sfdisk','--dump',diskname).decode()
    script=request(dump,diskname,info['old'],info['new'],info['guid'])
    call('udevadm','settle','--timeout=30')
    try:
        call(*flags(diskname,True),stdin=script)
    finally:
        protect()
    offline()
    check(call('sfdisk','--dump',diskname).decode()==dump,'unexpected dry-run change')
    print('KIRIN sfdisk dry run passed')
    return script


def report_failure(exc):
    print('KIRIN stopped',phase,type(exc).__name__,str(exc)[:60] if isinstance(exc,(SystemExit,ValueError)) else '')


def audit_only():
    try:
        setup()
        prepare()
        print('KIRIN Plan verified')
    except BaseException as exc:
        report_failure(exc)
        raise SystemExit(1)
