"""Read only installed vendor service metadata. No service start, tracing or changes."""
import getpass
import re
import sys

from lab.build import check
from scripts import inspect_boot

QUERY = """set -eu
export LC_ALL=C
test "$(uname -r)" = 5.4.96-arm64-desktop
test "$(findmnt -nro SOURCE -M /)" = /dev/sdd3
test "$(cat /proc/1/comm)" = systemd
systemctl --version | head -1
systemctl show deepin-elf-verify.service --no-pager -p ActiveState -p SubState -p FragmentPath -p DefaultDependencies -p Before -p After -p Type -p Requires
grep -E '^(ExecStart|Before|After|ConditionPathExists|WantedBy)=' /lib/systemd/system/deepin-elf-verify.service
dpkg-query -W -f='${Package} ${Version} ${Architecture}\n${Depends}\n' deepin-elf-verify
dpkg-query -L deepin-elf-verify | grep -E '^/(usr/sbin|usr/bin|usr/lib|etc/systemd|lib/systemd|usr/share/doc)/' | head -35
test -x /usr/sbin/deepin-elf-verify
if command -v readelf >/dev/null; then
    readelf -d /usr/sbin/deepin-elf-verify | grep NEEDED
fi
"""


if __name__=='__main__':
    check(len(sys.argv)==2 and sys.stdin.isatty() and
          re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',sys.argv[1]),'target')
    run=inspect_boot.command_runner(sys.argv[1],getpass.getpass('UOS SSH (hidden): '))
    print(run(QUERY).decode('ascii',errors='replace')[:3200])
