"""Temporary Ubuntu RAM desktop. Read Daily's login verifier, never attach a writable home."""
from lab.build import check
from trial import jammy_daily_build as daily
from trial.system_build import replace

FLAGS = daily.FLAGS.replace(' kirin_daily', ' kirin_data_check')
KEY = daily.KEY
pack = daily.old.pack

LOGIN = b"""def ram_login(data):
    cmd('mount','-t','ext4','-o','ro,noload,noexec,'+options,str(data),str(holder))
    try:
        previous = account()
        check(previous is not None, 'Daily profile missing')
    finally:
        cmd('umount',str(holder))
    check(guard['check_layout'](cfg)==data and not holder.is_mount(), 'release')
    configure(previous, True)
    check(not home.is_mount() and (home.stat().st_dev == root.stat().st_dev), 'home must be in RAM')
    check(all((Path('/sys/class/block')/(cfg['disk']+n)/'ro').read_text().strip()=='1'
              for n in ('','1','2','3','4','5','6','7')), 'read-only disk')
    (root/'etc/hostname').write_text('jammy-maintenance\\n')
    (root/'etc/hosts').write_text('127.0.0.1 localhost\\n127.0.1.1 jammy-maintenance\\n')
    print('KIRIN - Maintenance RAM only. Internal disk read-only. No files saved.',flush=True)


"""

# The operator starts this explicitly in a terminal. There is no SSH boot service.
SSH = b"""#!/bin/dash
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
if [ "$(id -u)" != 0 ]; then exec /usr/bin/sudo -- /usr/local/bin/kmaint; fi
grep -qw kirin_data_check /proc/cmdline
test "$(findmnt -nro FSTYPE -M /)" = overlay
test "$(findmnt -nro FSTYPE -T /home/ubuntu)" = overlay
test "$(wc -l </proc/swaps)" = 1
for dev in sdd sdd1 sdd2 sdd3 sdd4 sdd5 sdd6 sdd7; do
    test "$(cat /sys/class/block/$dev/ro)" = 1
done
test ! -e /sys/class/block/sdd8
if grep -q ' /dev/sdd' /proc/self/mountinfo; then exit 1; fi
cd /run/initramfs/etc/kirin
install -d -m 755 /run/sshd /etc/kirin
install -d -m 700 /run/kirin-ssh
if [ ! -e /etc/kirin/authorized_keys ]; then
    install -m 644 authorized_keys /etc/kirin/authorized_keys
fi
cmp authorized_keys /etc/kirin/authorized_keys
if [ ! -e /run/kirin-ssh/host ]; then
    ssh-keygen -q -t ed25519 -f /run/kirin-ssh/host -N ''
fi
echo 'RAM only. Disk read-only. Keep this window open. Ctrl+C stops SSH.'
ssh-keygen -lf /run/kirin-ssh/host.pub
exec /usr/sbin/sshd -De -f /run/initramfs/etc/kirin/ssh-local.conf
"""


def parts(cfg, base):
    entry, files = daily.parts(cfg, base)
    entry = replace(entry, entry[entry.index(b'    grep -qw kirin_daily'):entry.index(b'    trap - EXIT')],
                    b'    grep -qw kirin_data_check /proc/cmdline\n')
    src = files[KEY][1]
    src = replace(src, b"('1','2','3','4','6','7')", b"('','1','2','3','4','5','6','7')")
    src = src[:src.index(b'def publish():')] + LOGIN + src[src.index(b'def boot():'):]
    src = replace(src, b'    start_home(data)', b'    ram_login(data)')
    src = replace(src, b"'kirin_daily'", b"'kirin_data_check'")
    for forbidden in (b"'rw,", b'os.chown(', b'desktop.img', b'losetup', b'--lazy', b'mkfs'):
        check(forbidden not in src, 'RAM guard')
    compile(src, KEY, 'exec')
    files[KEY] = (0o600, src)
    for name in ('usr/local/lib/kirin/close-home', 'etc/systemd/system/kirin-home.service',
                 'etc/systemd/system/multi-user.target.d/kirin-home.conf', 'usr/local/bin/codex'):
        del files['payload/'+name]
    files['payload/usr/local/bin/kmaint'] = (0o755, SSH)
    check('shutdown' not in files and b'kirin_daily' not in entry+src, 'maintenance isolation')
    return entry, files
