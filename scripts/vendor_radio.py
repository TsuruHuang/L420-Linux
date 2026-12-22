"""Collect fixed device software from UOS, never user Wi-Fi settings."""
import argparse
import getpass
import re
import json
import ipaddress
import sys
import tarfile
import io
from scripts import inspect_boot, collect

CACHE = collect.ROOT / 'references/network'
CFG = 'vendor/etc/cfg_noah_nr_vb.ini'
PREFIX = 'vendor/firmware/hi1105/pilot/'
NAMES = [CFG]+[PREFIX+n for n in ('wifi_cfg','bfgx_cfg','bfgx_and_wifi_cfg','VECTORS.bin',
                                  'RAM_VECTOR.bin','WL_ITCM.bin','PLAT_RAM_EXCEPTION.bin')]

# Independently recorded during the original UOS survey (ssh.log, lines 9484–9511).
HISI = {
    'sbin/wpa_supplicant': '861fd8848769dfdc092fb2924bf9a202fdc55bd51278840c50e3a990ecc2c037',
    'usr/lib/aarch64-linux-gnu/libssl.so.1.1': '3aa08d28281cf354e73cb7e43866b1ebc4ebddcd8bfdb04df2ea241520e33c95',
    'usr/lib/aarch64-linux-gnu/libcrypto.so.1.1': '8dafbdfaa89c50815edeccc8fcc37cd90824ef2191142022b44267030a86f5bd',
}


def hisi(run):
    """Retrieve only the three pinned software files, never Wi-Fi profiles or keys."""
    output = run("""set -eu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(uname -r)" = 5.4.96-arm64-desktop
test "$(dpkg-query -W -f='${Version}' wpasupplicant)" = '2:2.9.22.8-1+hisi'
test "$(dpkg-query -W -f='${Version}' libssl1.1:arm64)" = '1.1.1d.21-deepin1'
cd /
for p in """ + ' '.join(HISI) + r"""; do
    test -f "$p" && test ! -L "$p"
    case "$p" in
      sbin/*) pkg=wpasupplicant ;;
      *) pkg=libssl1.1:arm64 ;;
    esac
    dpkg-query -L "$pkg" | grep -Fxq "/$p"
    sha256sum "$p"
done
""")
    sums = {n.decode(): h.decode() for h,n in re.findall(rb'^([a-f0-9]{64})  ([^\s]+)$',output,re.M)}
    if sums != HISI:
        raise ValueError('stock Wi-Fi software changed')
    stream = run('cd / && tar -cf - -- '+' '.join(HISI))
    start = stream.find(b'sbin/wpa_supplicant\0')
    if not 0 <= start <= 4096 or len(stream) > 16_000_000:
        raise ValueError('unexpected response')
    with tarfile.open(fileobj=io.BytesIO(stream[start:]),mode='r:') as tar:
        members = tar.getmembers()
        if len(members)!=3 or not all(m.isfile() and m.name in HISI for m in members):
            raise ValueError('unexpected inventory')
        files = {m.name:tar.extractfile(m).read() for m in members}
    if {n:collect.digest(v) for n,v in files.items()} != HISI:
        raise ValueError('stock Wi-Fi software transfer mismatch')
    folder=CACHE/'hisi'
    folder.mkdir(parents=True,exist_ok=True)
    for name, data in files.items():
        (folder/name.split('/')[-1]).write_bytes(data)
    print('UOS Wi-Fi program and two private libraries verified:',sum(map(len,files.values())),'bytes')


def read(run):
    command = """export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$(uname -r)" = 5.4.96-arm64-desktop || exit 1
test "$(dpkg-query -W -f='${Version}' hw-kv-conn)" = 2023.08.25 || exit 1
echo "CONTROLLER ${SSH_CONNECTION%% *}"
for p in /sys/class/net/*; do
 if [ "$(basename "$(readlink -f "$p/device/driver")")" = r8152 ]; then
   ip -o -4 addr show dev "${p##*/}" scope global | awk '{print "ETH",$4}'
 fi
done
cd /
for file in """+' '.join(NAMES)+r"""; do
    test -f "$file" && test ! -L "$file" || exit 1
    test "$(readlink -f "$file")" = "/$file" || exit 1
    dpkg-query -L hw-kv-conn | grep -Fxq "/$file" || exit 1
    expect=$(awk -v n="$file" '$2==n {print $1}' /var/lib/dpkg/info/hw-kv-conn.md5sums)
    if test -n "$expect"; then
        printf '%s  %s\n' "$expect" "$file" | md5sum --status -c || exit 1
        echo "packaged $file"
    fi
    sha256sum "$file" || exit 1
done
"""
    CACHE.mkdir(parents=True,exist_ok=True)
    rawscript=run('cat /vendor/1103start.sh')
    if collect.digest(rawscript[:2356]) == '9c9007b5f3557c7f7bb63b8b4573506df6c0837cb1296528d4e6655ecf903ac1':
        (CACHE/'driver-script.txt').write_bytes(rawscript[:2356])
    states=run(inspect_boot.SUDO+"-- /bin/cat /sys/hisys/boot/plat /sys/hisys/boot/wifi")
    print('Vendor status running count:',states.count(b'running'))
    result=run(command)
    rows=re.findall(rb'^([0-9a-f]{64})  (vendor/\S+)$',result,re.M)
    hashes={path.decode():d.decode() for d,path in rows}
    if set(hashes)!=set(NAMES) or hashes[CFG]!='2870f9b5f490c24911f668eb980561b500bcde6afabeab7f4b04232dd57ec681':
        raise ValueError('unexpected vendor package inventory')
    ip=ipaddress.IPv4Address(re.search(rb'^CONTROLLER ([0-9.]+)$',result,re.M)[1].decode())
    ethernet=[ipaddress.ip_interface(t.decode()) for t in re.findall(rb'^ETH ([0-9./]+)$',result,re.M)]
    if not ip.is_private or len(ethernet)!=1 or ip not in ethernet[0].network:
        raise ValueError('connect the wired adapter to the same private LAN')
    raw=run('cd / && tar -cf - -- '+' '.join(NAMES))
    first=raw.find(CFG.encode()+b'\0')
    if not 0<=first<=4096 or len(raw)>10000000:
        raise ValueError('unexpected transfer size')
    with tarfile.open(fileobj=io.BytesIO(raw[first:])) as archive:
        files={m.name:archive.extractfile(m).read() for m in archive if m.isfile() and m.name in NAMES}
    if {n:collect.digest(v) for n,v in files.items()}!=hashes:
        raise ValueError('vendor checksums differ')
    CACHE.mkdir(parents=True,exist_ok=True)
    for file,data in files.items():
        path=CACHE/file
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)
    info=dict(controller=str(ip),ethernet=str(ethernet[0].ip),files=hashes,utc=collect.timestamp(),
              package_matches=len(re.findall(rb'^packaged ',result,re.M)))
    (CACHE/'local.json').write_text(json.dumps(info,indent=2),encoding='utf8')
    print('Checked vendor files:',len(files),'bytes:',sum(map(len,files.values())),
          'package hashes:',info['package_matches'],'wired same subnet: yes')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('--hisi',action='store_true',help='only copy the verified factory Wi-Fi program and two libraries')
    parser.add_argument('--password', action='store_true',required=True)
    args=parser.parse_args()
    if not sys.stdin.isatty() or not re.fullmatch(r'[a-zA-Z0-9_][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',args.target):
        parser.error('trusted user@host and local terminal required')
    (hisi if args.hisi else read)(inspect_boot.command_runner(args.target,getpass.getpass('SSH password: ')))
