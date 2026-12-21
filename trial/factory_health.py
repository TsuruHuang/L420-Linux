#!/usr/bin/python3 -ISB
"""Read-only checks for the installed L420 desktop. No sudo or external requests."""
import os
from pathlib import Path
import subprocess
import sys

VERSIONS = dict(device='1.0-1', desktop='1.0-1', sound='1.0-2', wifi='1.1-1',
                clock='1.0-1', bluetooth='1.0-1', usb='1.0-1')


def output(*cmd):
    try:
        return subprocess.check_output(cmd, text=True, timeout=8, stdin=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def checks():
    yield 'Independent root', (output('findmnt','-nro','SOURCE,FSTYPE,FSROOT','-M','/') ==
                               '/dev/sdd8 ext4 /' and Path('/etc/kirin/factory-ready').is_file())
    yield 'First login', all(not os.path.lexists('/etc/kirin/'+n) for n in ('first-login','desktop-pending'))
    yield 'Package audit', output('dpkg','--audit')==''
    for name,version in VERSIONS.items():
        value=output('dpkg-query','-W','-f=${Status} ${Version}','kirin-l420-'+name)
        yield name+' '+version, value=='install ok installed '+version
    yield 'Speaker amplifier', all(output('systemctl','is-active',s)=='active' for s in
                                   ('kirin-speakers.service','kirin-amp.service'))
    yield 'Bluetooth controller', bool(list(Path('/sys/class/bluetooth').glob('hci*')))
    yield 'Wi-Fi menu', 'kirin-wifi@l420.local' in (output('gnome-extensions','list','--enabled') or '').split()
    if Path('/etc/kirin/online.json').is_file():
        yield 'Wi-Fi gateway', bool(output('ip','-4','route','show','default','dev','wlan0'))
        dns=output('resolvectl','dns','wlan0') or ''
        yield 'DNS configured', bool(dns.partition(':')[2].strip())
        yield 'Clock service ran', (output('systemctl','show','kirin-clock.service','-p','Result','--value')=='success'
                                    and (output('systemctl','show','kirin-clock.service','-p',
                                                'ExecMainStartTimestampMonotonic','--value') or '0')!='0')
    yield 'No failed system services', output('systemctl','--failed','--no-legend','--plain')==''


def main():
    if sys.platform!='linux' or os.geteuid()!=1000 or len(sys.argv)!=1:
        sys.exit('Run kcheck as ubuntu from a desktop terminal without sudo.')
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C')
    items=list(checks())
    for title,ok in items:
        print('OK   ' if ok else 'CHECK',title)
    failed=sum(not ok for title,ok in items)
    print('Pending checks:',failed)
    if failed:
        print('Wait for login and Wi-Fi, then run again. Do not reinstall.')
    return int(bool(failed))


if __name__=='__main__':
    sys.exit(main())
