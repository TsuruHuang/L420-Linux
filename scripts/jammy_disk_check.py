"""Read-only UOS preflight and Windows-only encrypted menu backup. No reboot."""
import contextlib
import getpass
import io
import ipaddress
import json
import re
import sys
import win32crypt

from lab.build import check
from scripts import trial_host as host, inspect_boot, collect, volume_inspect, jammy_retry_host as previous
from scripts.jammy_media import ROOT

CACHE = ROOT/'disk'
MENU = 'a6de401cb1b8159f78f2c0a990188212d78af6327f9eab3424ab706278bda156'


def login():
    check(sys.stdin.isatty(),'interactive terminal required')
    target = input('UOS SSH (user@IPv4): ').strip()
    check(re.fullmatch(r'[\w][\w.-]*@[0-9.]+',target) and
          ipaddress.IPv4Address(target.split('@')[1]).is_private, 'local address')
    return target, getpass.getpass('UOS SSH password (hidden): ')


def preflight(target, secret):
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    run=inspect_boot.command_runner(target,secret,timeout=360)
    host.verify_return(run,folder)
    line=run("""set -e
test "$(uname -r)" = 5.4.96-arm64-desktop
test "$(findmnt -nro SOURCE -M /data)" = /dev/sdd5
LC_ALL=C df -B1 /data | awk 'END {print $4}'
""")
    free=int(line)
    print('Data free GiB:',free//(1<<30),flush=True)
    out=io.StringIO()
    with contextlib.redirect_stdout(out):
        volume_inspect.inspect(run)
    rows=out.getvalue().splitlines()
    check('data readonly errors ac 0 0 1' in rows and
          all(label+' 1 0 0 1 0' in rows for label in ('system','home')), 'old disks or power')
    print('Old volumes checked. Verifying boot files...',flush=True)
    host.operate(target,secret,'verify',folder,'jammy-retry')
    previous.ram.transfer(target,secret,'check',MENU)
    expected=previous.prepare(folder)[2]
    check(collect.digest(expected)==MENU,'menu')
    CACHE.mkdir(exist_ok=True)
    dest=CACHE/'eleven.dpapi'
    if not dest.exists():
        with dest.open('xb') as f:
            f.write(win32crypt.CryptProtectData(expected,'Jammy menu',None,None,None,1))
    check(win32crypt.CryptUnprotectData(dest.read_bytes(),None,None,None,1)[1]==expected,'backup')
    return dict(utc=collect.timestamp(),free_gib=free//(1<<30),menu_verified=True,old_volumes_clean=True)


if __name__=='__main__':
    CACHE.mkdir(exist_ok=True)
    try:
        result=preflight(*login())
    except (Exception,SystemExit) as exc:
        (CACHE/'check.json').write_text(json.dumps(dict(utc=collect.timestamp(),
            failed=type(exc).__name__,reason=str(exc)[:90] if isinstance(exc,(SystemExit,ValueError)) else '')))
        print('Check stopped. No install or reboot requested.')
        sys.exit(1)
    (CACHE/'check.json').write_text(json.dumps(result))
    print('Read-only check passed.')
