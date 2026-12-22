"""Appended to the maintenance checks by scripts.partition_stage. No physical disk write path."""
import contextlib
import ctypes
import gzip
import re
import shutil
import stat
import subprocess as sp
import tempfile
from pathlib import Path

work = Path('/run/kirin-root-v1')
image = work/'jammy.ext4'
root = work/'target'
lower = work/'source'
holder = work/'data'
boot = work/'boot'
size = 96 << 30
step = 'check'


def cmd(*args):
    p = sp.run(args, shell=False, capture_output=True, stdin=sp.DEVNULL, timeout=1500)
    check(p.returncode==0, Path(args[0]).name+' failed '+str(p.returncode))
    return p.stdout.strip()


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(4<<20):
            h.update(chunk)
    return h.hexdigest()


@contextlib.contextmanager
def mounted(path, target, kind='ext4', options='ro,noload,nodev,nosuid,noexec,noatime'):
    check(target.parent == work and not target.is_mount() and not any(target.iterdir()), 'mountpoint')
    check((path == image and target == root) or 'ro' in options.split(','), 'source must be read only')
    cmd('mount','-t',kind,'-o',options,str(path),str(target))
    try:
        check(target.is_mount() and (path==image or os.statvfs(target).f_flag & os.ST_RDONLY), 'mount check')
        yield
    finally:
        cmd('umount',str(target))


def check_sources():
    check(cmd('findmnt','-nro','FSTYPE','-T','/run') == b'tmpfs', 'RAM')
    check(shutil.disk_usage('/run').free > (3 if work.exists() else 7)*1024**3, 'RAM free')
    check(int(re.search(r'MemAvailable:\s*(\d+)',Path('/proc/meminfo').read_text())[1]) > (5 if work.exists() else 10)*1024**2,
          'memory headroom')
    check(digest(base/'preview-ram/image') == info['media'] and
          digest(base/'payload/usr/local/bin/kmaint') == info['entry'], 'source pin')
    if os.path.lexists(work):
        check(work.resolve()==work and work.stat().st_uid==0 and stat.S_IMODE(work.stat().st_mode)==0o700
              and {x.name for x in work.iterdir()}=={'boot','data','target','source','jammy.ext4'}
              and all(x.resolve()==x and not x.is_mount() for x in work.iterdir()),'unexpected stage')
        return
    work.mkdir(mode=0o700)
    for directory in (root,lower,holder,boot):
        directory.mkdir(mode=0o700)


def kit():
    with mounted(Path('/dev/sdd2'),boot):
        src = boot/'kirin-daily.gz'
        check(src.is_file() and not src.is_symlink() and digest(src)==info['daily'], 'Daily backup')
        with gzip.open(src,'rb') as cpio:
            h = cpio.read(110)
            n = int(h[94:102],16)
            count = int(h[54:62],16)
            check(h.startswith(b'070701') and n == len(b'kirin-codex.tgz\0') and
                  cpio.read(n)==b'kirin-codex.tgz\0' and 100000000<count<220000000, 'kit header')
            cpio.read(-(110+n)%4)
            raw = cpio.read(count)
    check(len(raw)==count and hashlib.sha256(raw).hexdigest()==info['tools'],'kit integrity')
    dest = root/'usr/local/lib/kirin-codex'
    dest.mkdir(mode=0o755)
    sp.run(['tar','--no-same-owner','-xzf','-','-C',str(dest)],input=raw,capture_output=True,
           timeout=300,check=True)
    check((dest/'bin/codex').is_file() and (dest/'codex-path/rg').is_file(),'kit files')


def compile_desktop_defaults(target):
    # Daily compiles these during its own boot. Independent copies only the payload.
    folder = target/'usr/share/glib-2.0/schemas'
    override = folder/'99_kirin.gschema.override'
    cache = folder/'gschemas.compiled'
    check(folder.resolve()==folder and override.is_file() and not override.is_symlink()
          and cache.is_file() and not cache.is_symlink(), 'desktop schema paths')
    check('[org.gnome.desktop.session]\nidle-delay=0\n' in override.read_text(),
          'missing idle policy')
    cmd('/usr/bin/glib-compile-schemas',str(folder))
    check(cache.is_file() and not cache.is_symlink() and cache.stat().st_size>0, 'desktop schema cache')
    for schema,key,expected in [('session','idle-delay',b'uint32 0'),('interface','enable-animations',b'false')]:
        actual = cmd('/usr/bin/env','GSETTINGS_BACKEND=memory','/usr/bin/gsettings','--schemadir',str(folder),
                     'get','org.gnome.desktop.'+schema,key)
        check(actual==expected, 'incorrect desktop default '+key)


def setup_account(hashed):
    # Reuse just the account rows prepared at maintenance login. No chroot
    # executables from a temporary path and no access to the UOS account DB.
    for name in ('passwd','shadow','group','gshadow','subuid','subgid'):
        path = root/'etc'/name
        check(path.resolve()==path and path.is_file() and path.stat().st_uid==0,'account table')
        rows = path.read_bytes().splitlines()
        current = (Path('/etc')/name).read_bytes().splitlines()
        user, = [line for line in current if line.startswith(b'ubuntu:')]
        check(not any(line.startswith(b'ubuntu:') for line in rows),'existing account')
        if name=='shadow':
            check(user.split(b':')[1]==hashed,'login does not match')
        if name=='passwd':
            check(user.split(b':')[2:4]==[b'1000',b'1000'] and
                  user.endswith(b':/home/ubuntu:/bin/bash'),'user properties')
        if name in ('group','gshadow'):
            for group in (b'adm',b'sudo',b'audio',b'video',b'plugdev'):
                i, = [i for i,r in enumerate(rows) if r.split(b':')[0]==group]
                parts=rows[i].split(b':')
                members=parts[3].split(b',') if parts[3] else []
                check(b'ubuntu' not in members,'group mismatch')
                rows[i]=b':'.join(parts[:3]+[b','.join(members+[b'ubuntu'])])
        path.write_bytes(b'\n'.join(rows+[user])+b'\n')
    overrides=root/'var/lib/dpkg/statoverride'
    check(not overrides.is_symlink() and (not overrides.exists() or b'wpa_supplicant' not in
                                         overrides.read_bytes()), 'existing override')
    with overrides.open('ab') as f:
        f.write(b'root root 0 /sbin/wpa_supplicant\n')
    stock=root/'usr/sbin/wpa_supplicant'
    check(stock.is_file() and stock.resolve()==stock,'wireless client')
    stock.chmod(0)
    home=root/'home/ubuntu'
    home.mkdir(mode=0o700)
    os.chown(home,1000,1000)
    shutil.copytree(base/'payload',root,dirs_exist_ok=True)
    shutil.copytree(base/'vendor',root/'vendor',symlinks=True)


def profile():
    cfg = json.loads((base/'etc/kirin/preview.json').read_bytes())
    with mounted(data,holder):
        source = holder/'root/.kirin-jammy-home-v1'
        check((holder/'root').stat().st_ino==cfg['anchor'],'profile anchor')
        for path, uid in ((holder/'root',0),(source,0),(source/'ubuntu',1000)):
            st=path.lstat()
            check(stat.S_ISDIR(st.st_mode) and st.st_uid==st.st_gid==uid and
                  stat.S_IMODE(st.st_mode)==0o700 and st.st_dev==holder.stat().st_dev,'profile path')
        account=source/'account'
        s=account.lstat()
        check(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==0 and s.st_nlink==1
              and stat.S_IMODE(s.st_mode)==0o600 and s.st_size<=256,'account')
        hashed=account.read_bytes()
        check(re.fullmatch(rb'\$(?:y|6)\$[./a-zA-Z0-9$=]{36,250}',hashed),'verifier')
        if (root/'etc/machine-id').exists():
            check((root/'etc/machine-id').read_bytes()==b'' and not (root/'home/ubuntu').exists()
                  and (root/'etc/hostname').read_text()=='jammy-l420\n'
                  and (root/'etc/gdm3/custom.conf').read_text().endswith('AutomaticLoginEnable=False\n')
                  and not (root/'vendor').exists() and not (root/'etc/kirin/partition-v1').exists(),
                  'not the interrupted pre-login copy')
            setup_account(hashed)
        else:
            configure(hashed)
        check(any(line.startswith(b'ubuntu:'+hashed+b':') for line in (root/'etc/shadow').read_bytes().splitlines()),
              'login verifier')
        home=root/'home/ubuntu'
        check(home.is_dir() and not home.is_symlink() and home.stat().st_uid==1000,'target account')
        cmd('cp','-ax','--',str(source/'ubuntu')+'/.',str(home))
    check((home/'bin').resolve()==home/'bin','tool directory')
    for name,sha in info['controls'].items():
        f=home/'bin'/name
        st=f.lstat()
        check(stat.S_ISREG(st.st_mode) and st.st_uid==1000 and st.st_nlink==1 and digest(f)==sha,
              'user launcher '+name)
        text=f.read_bytes()
        check(text.count(b'kirin_daily')==1,'guard')
        text=text.replace(b'kirin_daily',b'kirin_partition')
        if name in ('codex','rg'):
            text=text.replace(b"Path('/opt/kirin-codex')",b"Path('/usr/local/lib/kirin-codex')")
        compile(text,name,'exec')
        f.write_bytes(text)
    # New root uses the same radio and lease handler, with its actual root type.
    lease=root/'usr/local/lib/kirin/lease'
    text=lease.read_bytes()
    check(text.count(b"['/','overlay']")==1,'lease')
    lease.write_bytes(text.replace(b"['/','overlay']",b"['/','ext4']"))
    temp=root/'usr/local/bin/kmaint'
    check(digest(temp)==info['entry'],'unexpected helper')
    temp.unlink()
    with (root/'usr/local/bin/kssh').open('xb') as stream:
        stream.write(info['kssh'])
        os.fchmod(stream.fileno(),0o755)
    check(not (root/'etc/systemd/system/kirin-home.service').exists() and
          not os.access(root/'usr/sbin/wpa_supplicant',os.X_OK),'service guards')
    for unit in ('systemd-networkd.service','systemd-networkd.socket','systemd-networkd-wait-online.service',
                 'dbus-org.freedesktop.network1.service','networkd-dispatcher.service'):
        check(os.readlink(root/'etc/systemd/system'/unit)=='/dev/null','missing networkd mask')
    check({'LP_NUM_THREADS=3','GALLIUM_DRIVER=llvmpipe'} <= set((root/'etc/environment').read_text().splitlines()),
          'missing renderer limits')
    compile_desktop_defaults(root)
    standalone_login(root)
    # Preserve PT only within this new system. Never touch the hardware clock.
    zone='America/Los_Angeles'
    check((root/'usr/share/zoneinfo'/zone).is_file(),'timezone')
    (root/'etc/localtime').unlink(missing_ok=True)
    (root/'etc/localtime').symlink_to('../usr/share/zoneinfo/'+zone)
    (root/'etc/timezone').write_text(zone+'\n')


def main():
    global step
    offline()
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C', HOME='/root')
    os.umask(0o022)
    check(ctypes.CDLL(None).unshare(0x20000)==0,'namespace')
    cmd('mount','--make-rprivate','/')
    check_sources()
    step='new RAM file'
    fresh=not os.path.lexists(image)
    if fresh:
        with image.open('xb') as f:
            os.fchmod(f.fileno(),0o600)
            f.truncate(size)
    st=image.lstat()
    check(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and image.resolve()==image and
          st.st_dev==Path('/run').stat().st_dev and st.st_size==size, 'RAM file only')
    if fresh:
        cmd('mke2fs','-q','-t','ext4','-b','4096','-m','1','-i','32768','-L','KirinJammy',
            '-J','size=128','-E','nodiscard,lazy_itable_init=1,lazy_journal_init=0',str(image))
    else:
        check(not cmd('losetup','-j',str(image)), 'still attached')
        cmd('e2fsck','-fn',str(image))
    print('KIRIN RAM file ready')
    with mounted(image,root,options='loop,rw,noatime,nodev,nosuid,errors=remount-ro'):
        step='system copy'
        if fresh:
            check({p.name for p in root.iterdir()}=={'lost+found'},'empty root')
            with mounted(base/'preview-ram/image', lower, 'squashfs','loop,ro,nodev,nosuid'):
                check(int(cmd('du','-sx','-B1',str(lower)).split()[0]) < shutil.disk_usage('/run').free-(1600<<20),
                      'insufficient staging RAM')
                cmd('cp','-ax','--',str(lower)+'/.',str(root))
        print('KIRIN system copied')
        step='profile'
        profile()
        print('KIRIN account and launchers prepared')
        step='tools'
        kit()
        (root/'etc/kirin').mkdir(exist_ok=True)
        with (root/'etc/kirin/partition-v1').open('x') as f:
            f.write('jammy-independent-1\n')
        check((root/'usr/lib/systemd/systemd').is_file() and
              (root/'etc/gdm3/custom.conf').read_text().find('AutomaticLoginEnable=False')>=0,
              'login configuration')
        cmd('sync','-f',str(root))
    step='readback'
    check(not cmd('losetup','-j',str(image)), 'loop still active')
    cmd('e2fsck','-fn',str(image))
    offline()
    print('KIRIN RAM file MiB',image.stat().st_blocks//2048)
    print('KIRIN RAM root verified')


if __name__=='__main__':
    try:
        main()
    except BaseException as exc:
        print('KIRIN stopped',step,type(exc).__name__,str(exc)[:50] if isinstance(exc,SystemExit) else '')
        sys.exit(1)
