"""Only count known ext4 diagnostics. No filenames, identifiers or file contents in results."""
from scripts import jammy_disk_inspect as status, inspect_boot, system_host
import json
import shlex

SUMMARY = r"""
    fs=os.statvfs(str(DATA))
    print('available MiB',fs.f_bavail*fs.f_frsize//2**20)
    print('ac',int(any(p.read_text().strip()=='1' for p in Path('/sys/class/power_supply').glob('*/online'))))

    env=dict(os.environ,LC_ALL='C')
    for name in ['desktop.img','desktop.before-recovery-01','desktop.recovered-02','desktop.before-recovery-02']:
        p=folder/name
        if not p.exists():
            continue
        attrs=p.lstat()
        require(stat.S_ISREG(attrs.st_mode) and attrs.st_uid==attrs.st_gid==0
                and attrs.st_size==32<<30 and fsid(p)==cfg['volume']
                and not tool('/sbin/losetup','-j',str(p)),'not the expected file')
        print(name,'missing KiB',max(0,attrs.st_size-attrs.st_blocks*512)//1024)
        if name not in ('desktop.img','desktop.recovered-02'):
            continue
        import struct
        with p.open('rb') as f:
            f.seek(1024)
            sb=f.read(1024)
        print('pending',int(bool(struct.unpack_from('<I',sb,96)[0]&4)))
        def command(argv):
            r=subprocess.run(argv+[str(p)],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,timeout=240)
            return r.returncode,r.stdout.lower()
        rc,s=command(['/sbin/e2fsck','-fn'])
        print('status',rc,'lines',s.count(b'\n'))
        for line in s.splitlines()[:55]:
            if line.startswith((b'inode ',b'group ',b'block bitmap',b'free ',b'directory inode ',b'error ',b'root inode',b'pass ')):
                print(line.split(b'/')[0][:92].decode('ascii','replace'))
        for token in (b'inode',b'bitmap',b'checksum',b'corrupt',b'invalid',b'directory',
                      b'journal',b'error reading',b'free blocks',b'bad magic',b'extent',b'zero',b'wrong'):
            if token in s:
                print(token.decode(),s.count(token))
        for path in ['/','/usr','/home','/etc','/home/ubuntu/jammy-check','/etc/kirin/jammy-installed']:
            rc,s=command(['/sbin/debugfs','-R','stat '+path])
            print(path,'exists',int(b'type:' in s),'checksum',int(b'checksum does not match' in s))
main(json.loads(sys.argv[1]))
"""


def main():
    cfg=dict(layout=status.layout(),volume=status.deploy.blank()[0]['volume'])
    src=system_host.program().split('def verify(')[0]+status.PROBE.split('    with path.open')[0]+SUMMARY
    compile(src,'summary','exec')
    run=inspect_boot.command_runner(*status.deploy.audit.login(),timeout=360)
    print(run(inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(src)+' '+shlex.quote(json.dumps(cfg))).decode())


if __name__=='__main__':
    main()
