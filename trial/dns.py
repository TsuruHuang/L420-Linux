#!/usr/bin/python3 -I
"""Accept numeric IPv4 nameservers only. This hook runs on the temporary Ubuntu filesystem."""
import ipaddress
import os
from pathlib import Path


def resolvers(value):
    result = []
    for item in value.split():
        try:
            addr = ipaddress.IPv4Address(item)
        except ValueError:
            continue
        if not (addr.is_multicast or addr.is_unspecified or addr.is_loopback or addr.is_reserved):
            result.append('nameserver ' + str(addr) + '\n')
    return ''.join(result[:3])


if __name__ == '__main__':
    if 'kirin_ethernet' not in Path('/proc/cmdline').read_text().split():
        raise SystemExit(0)
    if os.environ.get('reason') in ('BOUND', 'RENEW', 'REBIND', 'REBOOT', 'EXPIRE', 'STOP'):
        current = Path('/etc/resolv.conf')
        if current.is_symlink() or not current.is_file():
            raise SystemExit(1)
        current.write_text(resolvers(os.environ.get('new_domain_name_servers', '')))
