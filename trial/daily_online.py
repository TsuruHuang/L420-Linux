#!/usr/bin/python3 -ISB
"""On-demand IPv4 for the verified Daily WLAN. No radio or boot changes."""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys


IP = '/usr/sbin/ip'
DNS = '/usr/bin/resolvectl'
ENV = {'LANG': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'}


def require(ok, message):
    if not ok:
        raise SystemExit('Daily: ' + message)


def read(*argv):
    return subprocess.check_output(argv, env=ENV, timeout=6, text=True).strip()


def plan(cidr, gateway, defaults, servers, use_link):
    local = ipaddress.IPv4Interface(cidr)
    router = ipaddress.IPv4Address(gateway)
    net = local.network
    require(any(net.subnet_of(ipaddress.IPv4Network(block))
                for block in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
            and router in net and router not in (local.ip, net.network_address, net.broadcast_address),
            'different network')
    require(not defaults or (len(defaults) == 1 and defaults[0].get('dev') == 'wlan0'
            and defaults[0].get('gateway') == gateway), 'existing route differs')
    require(servers in ([], [gateway]) and use_link in ('yes', 'no'), 'existing DNS differs')
    commands = []
    if not servers:
        commands.append((DNS, 'dns', 'wlan0', gateway))
    if use_link == 'no':
        commands.append((DNS, 'default-route', 'wlan0', 'yes'))
    if not defaults:
        commands.append((IP, 'route', 'add', 'default', 'via', gateway, 'dev', 'wlan0'))
    return commands


def state():
    addresses = json.loads(read(IP, '-j', '-4', 'addr', 'show', 'dev', 'wlan0'))
    entries = [a for a in addresses[0]['addr_info'] if a.get('scope') == 'global']
    require(len(entries) == 1, 'connect Kirin Wi-Fi first')
    current = entries[0]['local'] + '/' + str(entries[0]['prefixlen'])
    stored = (Path.home() / 'bin/.kirin-net').read_text().split()
    require(len(stored) == 2 and str(ipaddress.IPv4Interface(current).network) == stored[0],
            'different network')
    defaults = json.loads(read(IP, '-j', '-4', 'route', 'show', 'default'))
    servers = read(DNS, 'dns', 'wlan0').split(':', 1)[1].split()
    route = read(DNS, 'default-route', 'wlan0').split(':', 1)[1].strip()
    return plan(current, stored[1], defaults, servers, route)


def main():
    require(os.getuid() == os.geteuid() == 1000 and Path.home() == Path('/home/ubuntu')
            and 'kirin_daily' in Path('/proc/cmdline').read_text().split(),
            'wrong session')
    actions = state()
    if sys.argv[1:] == ['--check']:
        print('Setup needed' if actions else 'Route and DNS ready')
        return
    require(len(sys.argv) == 1, 'usage: konline [--check]')
    if actions:
        require(os.isatty(0) and os.isatty(2), 'run konline in a local terminal')
        print('Daily: enabling Internet on the known Wi-Fi for this session.', flush=True)
        for command in actions:
            require(command in state(), 'network changed')
            subprocess.run(['/usr/bin/sudo', '--', *command], env=ENV, cwd='/', check=True)
    require(not state(), 'check the network before retrying')
    print('Route and DNS ready')


if __name__ == '__main__':
    main()
