"""Optional, per-WLAN Internet for Independent. Never manage the radio or its lease."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import runpy
import subprocess as sp
import sys
import time

STATE = Path('/run/initramfs/run/kirin-ssh')
CONFIG = Path('/etc/kirin/online.json')
OWNED = Path('/run/kirin-online-owned')
IP = '/usr/sbin/ip'
DNS = '/usr/bin/resolvectl'
DEV = 'wlan0'
METRIC = 650


def run(*args):
    if args[0] == DNS:
        # resolvectl's name lookup fails in this kernel's service namespace.
        index = int(Path('/sys/class/net', DEV, 'ifindex').read_text())
        if index <= 0 or args[2] != DEV:
            raise ValueError('unexpected interface')
        args = (*args[:2], str(index), *args[3:])
    return sp.check_output(args, stdin=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3,
                           env={'LC_ALL': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'},
                           text=True).strip()


def authorized(cfg, cidr, association):
    local = ipaddress.IPv4Interface(cidr)
    net = local.network
    gw = ipaddress.IPv4Address(cfg['gateway'])
    _, name, security = association
    return (security == 'WPA2' and bool(name)
            and hashlib.sha256(bytes.fromhex(name)).hexdigest() == cfg['ssid_sha256']
            and str(net) == cfg['network']
            and any(net.subnet_of(ipaddress.IPv4Network(block))
                    for block in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
            and gw in net and gw not in (local.ip, net.network_address, net.broadcast_address))


def dhcp_options(cidr, options):
    applied, routers, nameservers = options
    if applied != cidr:
        raise ValueError('stale lease')
    local = ipaddress.IPv4Interface(cidr)
    net = local.network
    if not any(net.subnet_of(ipaddress.IPv4Network(block)) for block in
               ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('unexpected subnet')
    invalid = {local.ip,net.network_address,net.broadcast_address}
    routes = routers.split()
    gw = ipaddress.IPv4Address(routes[0]) if routes else None
    if gw is None or gw not in net:
        raise ValueError('missing local router')
    if gw in invalid:
        raise ValueError('invalid router')
    servers = []
    for value in nameservers.split():
        addr = ipaddress.IPv4Address(value)
        if (addr in invalid or addr.is_loopback or addr.is_multicast or addr.is_unspecified
                or addr.is_reserved or addr.is_link_local):
            raise ValueError('invalid DNS')
        if str(addr) not in servers:
            servers.append(str(addr))
    return str(gw), servers[:3] or [str(gw)]


def eligible(cfg):
    if not (STATE/'address-wanted').exists():
        return False
    # The lease worker writes address-applied just before publishing bound.
    for _ in range(5):
        if (STATE/'address-result').read_bytes() == b'bound':
            break
        time.sleep(.1)
    else:
        return False
    cidr = (STATE/'address-applied').read_text().strip()
    data = json.loads(run(IP, '-j', '-4', 'addr', 'show', 'dev', DEV))
    addresses = [a['local'] + '/' + str(a['prefixlen']) for a in data[0]['addr_info']
                 if a['scope'] == 'global']
    if addresses != [cidr]:
        return False
    if cfg == {'mode':'dhcp'}:
        return dhcp_options(cidr, json.loads((STATE/'address-options').read_bytes()))
    radio = runpy.run_path('/usr/local/lib/kirin/nearby.py')
    return authorized(cfg, cidr, radio['association']())


def route_matches(r, gateway):
    return (r.get('dev') == DEV and r.get('gateway') == gateway
            and r.get('metric') == METRIC and r.get('protocol') == 'static')


def plan(gateway, routes, servers, link, owned, enable, dns=None):
    dns = dns or [gateway]
    route = ('default', 'via', gateway, 'dev', DEV, 'proto', 'static', 'metric', str(METRIC))
    active = any(route_matches(r, gateway) for r in routes)
    if enable:
        if (any(not route_matches(r, gateway) for r in routes)
                or servers not in ([], dns) or link not in ('yes', 'no')
                or (not owned and (active or servers or link == 'yes'))):
            return None
        commands = []
        if not servers:
            commands.append((DNS, 'dns', DEV, *dns))
        if link == 'no':
            commands.append((DNS, 'default-route', DEV, 'yes'))
        if not active:
            commands.append((IP, '-4', 'route', 'add', *route))
        return commands
    commands = []
    if owned:
        if active:
            commands.append((IP, '-4', 'route', 'del', *route))
        if servers == dns:
            if link == 'yes':
                commands.append((DNS, 'default-route', DEV, 'no'))
            commands.append((DNS, 'dns', DEV, ''))
    return commands


def reconcile(gateway, enable, dns=None):
    marker = ' '.join([gateway, *(dns or [])])
    owned = OWNED.exists() and OWNED.read_text() == marker
    if not enable and not owned:
        return
    routes = json.loads(run(IP, '-j', '-4', 'route', 'show', 'default'))
    servers = run(DNS, 'dns', DEV).split(':', 1)[1].split()
    link = run(DNS, 'default-route', DEV).split(':', 1)[1].strip()
    commands = plan(gateway, routes, servers, link, owned, enable, dns)
    if commands is None:
        print('Existing network settings left unchanged')
        return
    if enable and not owned:
        with OWNED.open('x') as f:
            f.write(marker)
    try:
        for command in commands:
            try:
                run(*command)
            except sp.CalledProcessError:
                # Removing the address can remove its route between the list and del.
                if (enable or command[0] != IP or
                        any(route_matches(r,gateway) for r in
                            json.loads(run(IP, '-j', '-4', 'route', 'show', 'default')))):
                    raise
    except (OSError, sp.SubprocessError):
        if enable:
            reconcile(gateway, False, dns)
        raise
    if not enable:
        OWNED.unlink(missing_ok=True)


def automatic(enable):
    try:
        wanted = eligible({'mode':'dhcp'}) if enable else None
    except (FileNotFoundError, ValueError):
        wanted = None
    if OWNED.exists():
        # Legacy markers contain only the gateway. Preserve settings we did not install.
        previous = [str(ipaddress.IPv4Address(s)) for s in OWNED.read_text().split()]
        if not wanted or previous != [wanted[0], *wanted[1]]:
            reconcile(previous[0], False, previous[1:])
    if wanted:
        reconcile(wanted[0], True, wanted[1])


def main():
    if (os.getuid() != 0 or 'kirin_partition' not in Path('/proc/cmdline').read_text().split()
            or Path('/etc/kirin/partition-v1').read_bytes() != b'jammy-independent-1\n'
            or sys.argv[1:] not in ([], ['--clear'])):
        raise SystemExit(1)
    cfg = json.loads(CONFIG.read_bytes())
    if cfg == {'mode':'dhcp'}:
        automatic(len(sys.argv) == 1)
        return
    gateway = str(ipaddress.IPv4Address(cfg['gateway']))
    try:
        enable = len(sys.argv) == 1 and eligible(cfg)
    except FileNotFoundError:
        enable = False
    reconcile(gateway, enable)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Only report the failing stage. Keep network details out of the journal.
        tb = exc.__traceback__
        while tb.tb_next and tb.tb_next.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        stage = f'{tb.tb_frame.f_code.co_name}:{tb.tb_lineno}'
        if isinstance(exc, sp.CalledProcessError):
            stage += f' {Path(exc.cmd[0]).name} {exc.cmd[1]} exit {exc.returncode}'
        sys.exit(f'Kirin Internet setup failed ({stage}, {type(exc).__name__})')
