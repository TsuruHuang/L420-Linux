"""Independent clock correction. Do not adjust the shared hardware clock."""
from email.utils import parsedate_to_datetime
import os
from pathlib import Path
import subprocess
import sys
import time

SITES = ('https://www.baidu.com/', 'https://ubuntu.com/')


def sample(url):
    args = ['/usr/bin/curl', '-q', '--ipv4', '--head', '--silent', '--fail',
            '--max-time', '8', '--noproxy', '*', '-H', 'Cache-Control: no-cache', url]
    # No clock privilege or root groups in the network client.
    options = dict(user=65534, group=65534, extra_groups=[]) if os.geteuid() == 0 else {}
    data = subprocess.check_output(args, env={'LC_ALL': 'C'}, timeout=10,
                                   stdin=subprocess.DEVNULL, **options)
    stamp = time.monotonic()
    dates = [line[5:].strip() for line in data.splitlines() if line.lower().startswith(b'date:')]
    if len(dates) != 1 or not data.startswith(b'HTTP/') or data.split()[1] != b'200':
        raise ValueError('no valid time')
    date = parsedate_to_datetime(dates[0].decode('ascii'))
    if date.tzinfo is None:
        raise ValueError('no time zone')
    return date.timestamp() + 0.5 - stamp


def correction(first, second, current):
    if abs(first - second) > 4:
        return None
    offset = (first + second) / 2 - current
    # Limit large changes to the observed local-clock offset.
    if abs(offset) > 300 and abs(offset + 8 * 3600) > 300:
        return None
    return offset


def main():
    if ('kirin_partition' not in Path('/proc/cmdline').read_text().split()
            or Path('/etc/kirin/partition-v1').read_text().strip() != 'jammy-independent-1'
            or sys.argv[1:] not in (['--check'], ['--apply'])):
        sys.exit(1)
    if not Path('/run/kirin-online-owned').is_file():
        print('Waiting for configured WLAN')
        return
    try:
        a, b = map(sample, SITES)
    except (ValueError, OSError, subprocess.SubprocessError, OverflowError):
        print('Time sources unavailable, no change')
        return
    offset = correction(a, b, time.time() - time.monotonic())
    if offset is None:
        print('Time outside tolerance, no change')
        return
    print('Clock adjustment estimate %.2f seconds' % offset)
    if abs(offset) > 3 and sys.argv[1] == '--apply':
        time.clock_settime(time.CLOCK_REALTIME, time.time() + offset)
        print('System clock corrected')


if __name__ == '__main__':
    main()
