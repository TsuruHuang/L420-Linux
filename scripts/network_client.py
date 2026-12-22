"""Pinned client for this project's Ubuntu LAN console. Never reuses the UOS login password."""
import argparse
import base64
import hashlib
import ipaddress
import json
import re
import shutil
import subprocess as sp
import tempfile
from pathlib import Path
from scripts.collect import digest
from scripts.offline_net import CACHE
from trial.network_build import DIR, identity, records

ROOT_CHECK = """set -eu
test "$(id -u)" = 1000
grep -qw kirin_remote /proc/cmdline
test "$(wc -l </proc/swaps)" = 1
grep -q ^ID=ubuntu /etc/os-release
if grep -qw kirin_system /proc/cmdline; then
    test -f /run/kirin-system-ready
    test ! -x /.kirin-ram
    test "$(findmnt -nro FSTYPE /)" = ext4
    test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
    test "$(findmnt -nro SOURCE /)" != "$(findmnt -nro SOURCE -M /home/ubuntu)"
    test "$(findmnt -nro FSTYPE -M /run)" = tmpfs
    test "$(findmnt -nro FSTYPE -M /tmp)" = tmpfs
    test "$(awk '$2=="/.kirin-ram/base/run/kirin-private/holder" {print $1}' /proc/mounts)" = /dev/sdd5
else
    test "$(findmnt -nro FSTYPE /)" = tmpfs
    test ! -f /run/kirin-system-ready
fi
"""


def fingerprint(line, addr):
    prefix = f'[{addr}]:2222 ssh-ed25519 '.encode()
    if not line.startswith(prefix):
        raise ValueError('unexpected endpoint or key type')
    raw = base64.b64decode(line[len(prefix):], validate=True)
    if len(raw) != 51 or not raw.startswith(b'\0\0\0\x0bssh-ed25519\0\0\0\x20'):
        raise ValueError('invalid host key')
    return 'SHA256:' + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')


def read_public_identity(addr):
    # Only query the specified device. No authentication or changes to trusted keys.
    git = shutil.which('git')
    scanner = Path(git).parent.parent/'usr/bin/ssh-keyscan.exe' if git else None
    line = sp.check_output([scanner if scanner and scanner.is_file() else 'ssh-keyscan',
                            '-T','6','-p','2222','-t','ed25519',str(addr)],
                           timeout=10, stderr=sp.DEVNULL).strip()
    line, = [row for row in line.splitlines() if not row.startswith(b'#')]
    return line, fingerprint(line, addr)


def write_private_key(path, raw):
    """Protect the empty Windows file before writing any key material."""
    import win32api
    import win32con
    import win32security as sec
    token=sec.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
    try:
        sid=sec.GetTokenInformation(token,sec.TokenUser)[0]
    finally:
        token.Close()
    acl=sec.ACL()
    acl.AddAccessAllowedAce(sec.ACL_REVISION,0x1f01ff,sid)
    path.touch(exist_ok=False)
    sec.SetNamedSecurityInfo(str(path),sec.SE_FILE_OBJECT,
        sec.DACL_SECURITY_INFORMATION | sec.PROTECTED_DACL_SECURITY_INFORMATION,None,None,acl,None)
    actual=sec.GetNamedSecurityInfo(str(path),sec.SE_FILE_OBJECT,
                                   sec.DACL_SECURITY_INFORMATION).GetSecurityDescriptorDacl()
    if actual.GetAceCount()!=1 or actual.GetAce(0)[2]!=sid:
        raise ValueError('temporary key access is not exclusive')
    path.write_bytes(raw)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('address',nargs='?',help='confirmed private address (defaults to the last paired one)')
    parser.add_argument('mode',choices=['identify','pair','check','transfer','shell','radio','battery','path','wireless-endpoint','tools','boot-id','home','system','install-tools','check-tools','display'])
    parser.add_argument('--fingerprint', help='exact SHA256 value already verified on the laptop')
    opt=parser.parse_args(argv)
    addr=ipaddress.IPv4Address(opt.address or (DIR/'last-ubuntu.txt').read_text(encoding='ascii').strip())
    if not any(addr in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        parser.error('private IPv4 required')
    target='ubuntu@'+str(addr)
    hostfile=DIR/('host-'+str(addr))
    asking=opt.mode=='pair'
    if opt.fingerprint and not asking:
        parser.error('fingerprint applies to pair only')
    if asking or opt.mode=='identify':
        line, offered = read_public_identity(addr)
        print(f'SSH {addr} 2222 {offered}',flush=True)
        if not asking:
            return 0
        if opt.fingerprint is None:
            if input('和 L420 本次屏幕完全一致吗？一致请输入 y，其他键取消 ').strip().lower()!='y':
                return 1
        elif opt.fingerprint != offered:
            raise ValueError('host fingerprint mismatch')
    with tempfile.TemporaryDirectory(prefix='kirin-client-') as td:
        tmp=Path(td)
        raw,pub=identity()
        if digest(pub)!=json.loads((DIR/'built.json').read_text())['client_public_sha256']:
            raise ValueError('client identity changed')
        write_private_key(tmp/'key',raw)
        (tmp/'known').write_bytes(line+b'\n' if asking else hostfile.read_bytes())
        options=['-F','none','-o','Port=2222','-i','key','-o','IdentitiesOnly=yes','-o','IdentityAgent=none',
                 '-o','PreferredAuthentications=publickey','-o','PasswordAuthentication=no',
                 '-o','KbdInteractiveAuthentication=no','-o','ForwardAgent=no','-o','ClearAllForwardings=yes',
                 '-o','UpdateHostKeys=no','-o','HostKeyAlgorithms=ssh-ed25519','-o','ConnectTimeout=7',
                 '-o','UserKnownHostsFile=known','-o','GlobalKnownHostsFile=none',
                 '-o','StrictHostKeyChecking=yes','-o','BatchMode=yes']
        def run(tool,*args):
            return sp.check_output([tool,*options,*args],cwd=td,timeout=90).strip()
        def query(command):
            return run('ssh','-T',target,command)
        if opt.mode=='shell':
            # The stock kernel hostname still mentions UOS. Identify the actual RAM session.
            terminal = ROOT_CHECK + r"""set +u
. /etc/os-release
if test -f /run/kirin-home-ready; then
    test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
    if test -f /run/kirin-system-ready; then
        echo "L420 | $PRETTY_NAME | System and home persist"
    else
        echo "L420 | $PRETTY_NAME | Only /home/ubuntu persists"
    fi
    kit=/home/ubuntu/kirin-tools-v1
    if test -x "$kit/bin/git" && test -x "$kit/bin/codex" && test -x "$kit/codex-path/rg"; then
        export PATH="$PATH:$kit/bin:$kit/codex-path" GIT_TEMPLATE_DIR="$kit/templates" GIT_PAGER=cat
        echo "Offline tools ready | git, rg, codex --version | Avoid storing credentials"
    fi
else
    echo "L420 | $PRETTY_NAME | RAM trial | Changes disappear on reboot"
fi
export PS1='ubuntu@kirin:\w\$ ' LANG=C.UTF-8
exec /bin/bash --noprofile --norc -i"""
            return sp.call(['ssh',*options,'-t',target,terminal],cwd=td)
        if opt.mode in ('install-tools','check-tools'):
            from scripts import toolkit
            record=records('toolkit.json')['lab']
            sha=record['sha256']
            installer=toolkit.installer(sha)
            if (record['smoke_sha256']!=digest(toolkit.SMOKE.encode()) or
                    record['installer_sha256']!=digest(installer.encode()) or
                    not record.get('recheck')):
                raise ValueError('toolkit not tested')
            query(ROOT_CHECK+"""
test "$(id -u)" = 1000
test -f /run/kirin-home-ready
test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
test ! -x /run/kirin-private
test "$(wc -l </proc/swaps)" = 1
grep -qw kirin_home /proc/cmdline
""")
            if opt.mode=='install-tools':
                if digest(toolkit.BUNDLE.read_bytes())!=sha:
                    raise ValueError('unverified toolkit')
                dest=query(f"""set -eu
test ! -e {toolkit.DEST}
test ! -L {toolkit.DEST}
test "$(df -BM --output=avail /tmp | tail -1 | tr -dc 0-9)" -gt 275
umask 077
mktemp -d /tmp/tools.XXXXXXXX""").decode()
                if not re.fullmatch('/tmp/tools[.][a-zA-Z0-9]{8}',dest):
                    raise ValueError('unexpected upload path')
                path=dest+'/tools.tar'
                try:
                    sp.run(['scp',*options,'-q',toolkit.BUNDLE,target+':'+path],cwd=td,check=True,timeout=420)
                    print(query('set -- '+path+'\n'+installer).decode())
                finally:
                    query('rm -f -- '+path+' && rmdir -- '+dest)
            print(query(toolkit.SMOKE).decode())
        elif opt.mode in ('pair','check'):
            result=query(ROOT_CHECK+
                         "echo KIRIN-USER-OK; uname -r; python3 --version")
            if not result.startswith(b'KIRIN-USER-OK'):
                raise ValueError('unexpected remote session')
            if asking:
                hostfile.write_bytes((tmp/'known').read_bytes())
            (DIR/'last-ubuntu.txt').write_text(str(addr), encoding='ascii')
            print(result.decode())
        elif opt.mode=='transfer':
            data=(CACHE/'wireless.tar').read_bytes()
            h=digest(data)
            if h!=records('offline-net.json')['runs'][0]['bundle_sha256']:
                raise ValueError('unexpected bundle')
            (tmp/'wireless.tar').write_bytes(data)
            dest=query('umask 077; mktemp -d /tmp/transfer.XXXXXXXX').decode()
            if not re.fullmatch('/tmp/transfer[.][a-zA-Z0-9]{8}',dest):
                raise ValueError('remote directory')
            path=dest+'/wireless.tar'
            run('scp','-q','wireless.tar',target+':'+path)
            if query('sha256sum '+path).split()[0].decode()!=h:
                raise ValueError('remote hash mismatch')
            run('scp','-q',target+':'+path,'back.tar')
            if (tmp/'back.tar').read_bytes()!=data:
                raise ValueError('round trip mismatch')
            print('SCP round trip checked:',len(data),'bytes')
        elif opt.mode=='radio':
            print(query("""export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
cat /run/radio-status 2>/dev/null
for i in wlan0 p2p0; do
  if test -d /sys/class/net/$i; then
    echo "$i $(cat /sys/class/net/$i/operstate)"
    ip -4 -o addr show dev "$i" scope global | awk 'END {print "local ipv4 count",NR}'
  fi
done
iw --version; wpa_supplicant -v | head -1
for p in /sys/class/ieee80211/*; do test ! -d "$p" || echo wireless-phy-present; done
test ! -S /run/kirin-radio || echo wifi-local-prompt-ready
""").decode())
        elif opt.mode=='display':
            probe=Path(__file__).resolve().parents[1]/'probes/system-display.sh'
            print(query(ROOT_CHECK+probe.read_text(encoding='ascii')).decode())
        elif opt.mode=='system':
            print(query(ROOT_CHECK+"""
test -f /run/kirin-system-ready
test ! -r /etc/kirin/host
test "$(stat -c %u /etc/kirin/initialized)" = 0
test "$(stat -c %u /)" = 0
test "$(stat -c %u /home/ubuntu)" = 1000
test "$(findmnt -nro SOURCE / | cut -c1-9)" = /dev/loop
test "$(findmnt -nro SOURCE -M /home/ubuntu | cut -c1-9)" = /dev/loop
test -z "$(dpkg --audit)"
dpkg-query -s less | grep '^Status: install ok installed$'
less --version | head -1
test -s /etc/kirin/initialized
boot=$(cat /proc/sys/kernel/random/boot_id)
test "${#boot}" -eq 36
if test "$(cat /etc/kirin/initialized)" = "$boot"; then
    grep -x installed /run/kirin-system-ready
else
    grep -x recovered /run/kirin-system-ready
fi
df -BM --output=target,fstype,size,avail / /home/ubuntu /run /tmp
""").decode())
        elif opt.mode=='home':
            print(query(ROOT_CHECK+"""
test -f /run/kirin-home-ready
test "$(id -u)" = 1000
test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
test ! -x /run/kirin-private
test -f /home/ubuntu/proof.txt && test ! -L /home/ubuntu/proof.txt
test "$(stat -c %s /home/ubuntu/proof.txt)" = 5
test "$(cat /home/ubuntu/proof.txt)" = 5827
echo 'Home test marker recovered, private holder inaccessible'
df -BM --output=size,avail /home/ubuntu
""").decode())
        elif opt.mode=='boot-id':
            line=query("set -e; grep -qw kirin_remote /proc/cmdline; cat /proc/sys/kernel/random/boot_id")
            if not re.fullmatch(rb'[0-9a-f-]{36}',line):
                raise ValueError('boot identification unavailable')
            print(digest(line))
        elif opt.mode=='battery':
            print(query("cat /sys/class/power_supply/*/capacity /sys/class/power_supply/*/status").decode())
        elif opt.mode=='wireless-endpoint':
            print(query("if test -r /run/kirin-wlan0.txt; then cat /run/kirin-wlan0.txt; "
                        "else tail -3 /run/radio-status; fi").decode())
        elif opt.mode=='tools':
            print(query("""set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
. /etc/os-release
echo "$PRETTY_NAME"
uname -m
getconf GNU_LIBC_VERSION
df -BM --output=size,avail /
for name in python3 git node npm codex gcc make curl; do
    if command -v "$name" >/dev/null; then echo "$name present"; else echo "$name absent"; fi
done
for device in /dev/dri/card0 /dev/dri/renderD128 /dev/fb0; do
    if test -e "$device"; then
        if test -r "$device" && test -w "$device"; then echo "$device accessible"; else echo "$device restricted"; fi
    fi
done
python3 -I -B -c 'import ssl,sqlite3; db=sqlite3.connect(":memory:"); assert db.execute("select 6*7").fetchone()==(42,); print(ssl.OPENSSL_VERSION, "sqlite ok")'
""").decode())
        elif opt.mode=='path':
            print(query(ROOT_CHECK+"""
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
set -- $SSH_CONNECTION
test "$1" = "$(cat /etc/kirin/controller)"
test "$4" = 2222
test "$(id -u)" = 1000
test "$(wc -l </proc/swaps)" = 1
if test -f /run/kirin-system-ready; then
    echo 'controller matched, uid 1000, ext4, no swap, persistent system and home'
elif test -f /run/kirin-home-ready; then
    test ! -x /run/kirin-private
    test "$(findmnt -nro FSTYPE -M /home/ubuntu)" = ext4
    test "$(awk '$2=="/run/kirin-private/holder" {print $1}' /proc/mounts)" = /dev/sdd5
    echo 'controller matched, uid 1000, tmpfs, no swap, persistent home'
else
    test -z "$(awk '$1 ~ "^/dev/(sd|nvme|vd|mmcblk|loop)" {print $1}' /proc/mounts)"
    echo 'controller matched, uid 1000, tmpfs, no swap, no mounted disk partitions'
fi
for n in eth0 wlan0; do
    if test -e "/sys/class/net/$n"; then
        echo "$n $(cat /sys/class/net/$n/operstate)"
        if ip -o -4 addr show dev "$n" | awk -v a="$3" '{split($4,b,"/"); if(b[1]==a) ok=1} END{exit !ok}'; then
            echo "SSH server address belongs to $n"
        fi
    fi
done
ip -4 route get "$1" from "$3" | awk '{for(i=1;i<NF;i++) if($i=="dev" && $(i+1) ~ /^(eth0|wlan0)$/) print "return route",$(i+1)}'
if test -x /opt/kirin-wifi/wpa_supplicant; then
    LD_LIBRARY_PATH=/opt/kirin-wifi OPENSSL_CONF=/dev/null /opt/kirin-wifi/wpa_supplicant -v | head -1
fi
""").decode())


if __name__=='__main__':
    raise SystemExit(main())
