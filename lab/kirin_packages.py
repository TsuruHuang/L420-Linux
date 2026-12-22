"""Install all seven locally assembled modules in a disposable VM, never on the reference."""
import argparse
import json
from pathlib import Path
import stat
import tempfile

from lab import build, factory_jammy as disk
from scripts import kirin_packages as pkg


def archive(groups):
    files, plan = pkg.release(groups)
    # Alter a single executable in a test revision, then install the original again.
    desktop = dict(groups['desktop'])
    path = 'usr/local/bin/kdual'
    mode, data = desktop[path]
    desktop[path] = mode, data+b'\n# simulated package upgrade\n'
    files['upgrade.deb'] = 0o600, pkg.deb('desktop', desktop, '1.0-2')
    plan['upgrade'] = pkg.digest(desktop[path][1])
    files['plan.json'] = 0o600, json.dumps(plan, sort_keys=True).encode()
    files['check.py'] = 0o600, (build.LAB/'kirin_profile.py').read_bytes().replace(b'\r\n',b'\n')
    files['profile.py'] = 0o600, pkg.read('independent/factory_profile.py')
    return pkg.tar(files)


def body(smoke):
    source = (build.LAB/'factory_jammy.sh').read_bytes().replace(b'\r\n', b'\n')
    if smoke:
        start = source.index(b'    mount --bind /dev /lower/dev')
        end = source.index(b'    echo JAMMY-COPIED')
        source = source[:start]+b"""    insmod /overlay.ko
    mkdir /run/upper /run/work
    mount -t overlay overlay -o lowerdir=/lower,upperdir=/run/upper,workdir=/run/work /newroot
""" + source[end:]
    source = b''.join(line for line in source.splitlines(True) if b'/usr/sbin/useradd' not in line)
    action = b"""    mount --bind /sys /newroot/sys
    mount -t tmpfs -o mode=755 tmpfs /newroot/run
    tar -xf /packages.tar -C /newroot/run
    /bin/busybox chroot /newroot /usr/bin/python3 -ISBu /run/check.py install
    umount /newroot/run
    umount /newroot/sys
"""
    source = source.replace(b'    umount /newroot/proc', action+b'    umount /newroot/proc')
    if smoke:
        source = source[:source.index(b'    umount /newroot\n')]+b"""    umount /newroot
    umount /lower
    echo JAMMY-FACTORY-PASS
    trap - EXIT
    exec poweroff -f
fi
exit 1
"""
    else:
        source = source.replace(b'cd /newroot\n', b"""mount --bind /dev /newroot/dev
mount -t tmpfs -o mode=755 tmpfs /newroot/run
tar -xf /packages.tar -C /newroot/run
/bin/busybox chroot /newroot /usr/bin/python3 -ISBu /run/check.py verify
umount /newroot/run
umount /newroot/dev
cd /newroot
""")
    build.check(source.count(b'/run/check.py install')==1 and
                source.count(b'/run/check.py verify')==int(not smoke), 'lab hooks')
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--fingerprint', required=True)
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    media = disk.verify_media(args.image)
    groups = pkg.components(pkg.collect(args.fingerprint))
    pkg.audit(args.fingerprint, groups)
    layer = build.Cpio()
    layer.add('factory22', body(args.smoke))
    layer.add('packages.tar', archive(groups), stat.S_IFREG|0o600)
    layer.add('TRAILER!!!', mode=0)
    with tempfile.TemporaryDirectory(dir=build.CACHE, prefix='factory22-') as tmp:
        target = disk.seed(Path(tmp))
        (target.parent/'ram.cpio').write_bytes((build.CACHE/'generic.cpio').read_bytes()+layer.raw)
        disk.boot(target, media)
        if not args.smoke:
            disk.boot(target)
    print('Jammy package install, isolated display update and rollback passed')


if __name__ == '__main__':
    main()
