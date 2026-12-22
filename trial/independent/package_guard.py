"""Allow only the existing Shared bind mounts for the Independent package controller."""
import re
from pathlib import Path


def shared_rows(rows):
    if len(rows) not in (1,2):
        return False
    seen = set()
    for row in rows:
        source, target, flags = row[3:6]
        if (target in seen or not {'rw','nosuid','nodev','noexec'} <= set(flags.split(','))
                or row[row.index('-')+1:row.index('-')+3] != ['ext4','/dev/sdd5']):
            return False
        if not ((target == '/mnt/Shared' and source == '/Shared') or
                (target == '/mnt/UOS-Home' and re.fullmatch(r'/home/[a-zA-Z0-9_][a-zA-Z0-9_.-]*',source))):
            return False
        seen.add(target)
    return '/mnt/Shared' in seen


def package_data():
    if call('findmnt','-nro','FSTYPE','-T','/run/user/1000') != 'tmpfs':
        return False
    node = Path('/sys/class/block/sdd5')
    number = (node/'dev').read_text().strip()
    rows = [s.split() for s in Path('/proc/self/mountinfo').read_bytes().decode('ascii','replace').splitlines()
            if s.split()[2]==number]
    flag = (node/'ro').read_text().strip()
    if flag == '1':
        return not rows
    return (flag == '0' and shared_rows(rows)
            and call('systemctl','is-active','kirin-shared.service')=='active'
            and (len(rows)==1 or call('systemctl','is-active','kirin-uos-home.service')=='active'))


def inspect_delivery(specs, assets):
    """Read back every packaged file in user tmpfs. No dpkg installation or service calls."""
    import stat
    begin(False, package_data)
    parent = Path('/run/user/1000')
    check(parent.resolve()==parent and parent.stat().st_uid==1000
          and stat.S_IMODE(parent.stat().st_mode)==0o700, 'private runtime')
    with tempfile.TemporaryDirectory(dir=parent,prefix='kirin-preview-') as tmp:
        root = Path(tmp)/'root'
        for name, info in sorted(specs.items()):
            check(re.fullmatch(r'kirin-l420-[a-z]+',name), 'module')
            data = sys.stdin.buffer.read(info['size'])
            check(len(data)==info['size'] and hashlib.sha256(data).hexdigest()==info['sha'], 'delivery')
            dest = Path(tmp)/(name+'.deb')
            dest.write_bytes(data)
            call('dpkg-deb','--extract',str(dest),str(root))
        check(not sys.stdin.buffer.read(1), 'unexpected bytes')
        counts = dict(identical=0, new=0, changed=0, inaccessible=0)
        found = set()
        for p in root.rglob('*'):
            check(not p.is_symlink(),'unexpected link')
            if p.is_dir():
                continue
            path = str(p.relative_to(root))
            check(path in assets and p.is_file(), 'unexpected package member')
            found.add(path)
            mode, sha = assets[path]
            check(stat.S_IMODE(p.stat().st_mode)==mode and hashlib.sha256(p.read_bytes()).hexdigest()==sha,
                  'file readback')
            old = Path('/')/path
            try:
                st = old.lstat()
                same = (stat.S_ISREG(st.st_mode) and old.resolve()==old and st.st_uid==0
                        and st.st_size==p.stat().st_size and stat.S_IMODE(st.st_mode)==mode
                        and hashlib.sha256(old.read_bytes()).hexdigest()==sha)
                counts['identical' if same else 'changed'] += 1
                if not same:
                    print('Review:', path)
            except FileNotFoundError:
                counts['new'] += 1
            except PermissionError:
                counts['inaccessible'] += 1
        check(found == set(assets),'missing package file')
        print('Staged files verified:',len(found),counts)


def verify_destinations(specs, members):
    """Only replace files already owned by the same module. Never adopt manual files."""
    begin(True, package_data)
    for name, paths in members.items():
        owned = set(call('dpkg-query','-L',name).splitlines()) if specs[name]['old'] else set()
        for path in paths:
            dest = Path('/')/path
            check(dest.resolve()==dest and not dest.is_symlink(), 'redirected package destination')
            if os.path.lexists(dest):
                check(str(dest) in owned and dest.is_file() and dest.stat().st_uid==0,
                      'manual file or different owner')
            else:
                check(str(dest) not in owned,'previous package file removed locally')
                result = subprocess.run(['dpkg-query','-S',str(dest)],capture_output=True,timeout=15)
                check(result.returncode==1 and not result.stdout, 'path reserved by another package')


def verify_contents(assets):
    import stat
    for path,(mode,expected) in assets.items():
        p = Path('/')/path
        check(p.resolve()==p and p.is_file() and p.stat().st_uid==0 and
              stat.S_IMODE(p.stat().st_mode)==mode and hashlib.sha256(p.read_bytes()).hexdigest()==expected,
              'post-install mismatch '+path)
    print('Verified installed Kirin files',len(assets))
