#!/usr/bin/python3 -ISB
"""RAM stays LAN-only. Only the installed Wi-Fi package can request Internet options."""
import json
import ipaddress
import os
from pathlib import Path
import subprocess as sp
import sys
import time

ROOT = Path('/run/initramfs')
STATE = ROOT/'run/kirin-ssh'
WANT = STATE/'address-wanted'
RESULT = STATE/'address-result'
APPLIED = STATE/'address-applied'
BIN = '/usr/local/lib/kirin/busybox'
HOOK = '/usr/local/lib/kirin/lease'
AUTO = False  # selected at package build time for the Independent desktop only


def validate(address, mask, controller):
    local = ipaddress.IPv4Interface(str(ipaddress.IPv4Address(address))+'/'+str(ipaddress.IPv4Address(mask)))
    ctrl = ipaddress.IPv4Address(controller) if controller is not None else None
    net = local.network
    if (not any(net.subnet_of(ipaddress.IPv4Network(block)) for block in
                ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')) or
            str(net.netmask) != mask or (ctrl is not None and ctrl not in net) or local.ip == ctrl or
            {ctrl, local.ip} & {net.network_address, net.broadcast_address}):
        raise ValueError('not a local lease')
    return str(local)


def report(code):
    tmp = STATE/('result-'+str(os.getpid()))
    tmp.write_text(code)
    tmp.replace(RESULT)


def address(action, cidr, *args):
    sp.run(['ip','-4','addr',action,cidr,'dev','wlan0',*args], check=True, timeout=5,
           stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
           env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin'})


def clear():
    if AUTO:
        (STATE/'address-options').unlink(missing_ok=True)
    if APPLIED.exists():
        address('del',str(ipaddress.IPv4Interface(APPLIED.read_text())))
        APPLIED.unlink()


def hook(event, env):
    if env.get('interface') != 'wlan0':
        raise ValueError('interface')
    if event == 'deconfig':
        clear()
        report('waiting')
    elif event in ('bound','renew') and WANT.exists():
        try:
            controller = None if AUTO else (ROOT/'etc/kirin/controller').read_text().strip()
            cidr = validate(env['ip'],env['subnet'],controller)
            seconds = int(env['lease'])
            if not 0 < seconds <= 0xffffffff:
                raise ValueError('lifetime')
        except (KeyError,ValueError):
            report('mismatch')
            return
        if APPLIED.exists() and APPLIED.read_text() != cidr:
            clear()
        address('replace',cidr,'valid_lft',str(seconds),'preferred_lft',str(seconds))
        if AUTO:
            tmp = STATE/('options-'+str(os.getpid()))
            tmp.write_text(json.dumps([cidr,env.get('router',''),env.get('dns','')]))
            tmp.replace(STATE/'address-options')
        APPLIED.write_text(cidr)
        report('bound')


def serve():
    report('starting')
    args = [BIN,'udhcpc','-i','wlan0','-s',HOOK,'-n','-f','-B','-t','7','-T','4','-o','-O','subnet']
    if AUTO:
        args += ['-O','3','-O','6']
    with sp.Popen(args,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin'},stdin=sp.DEVNULL,
                  stdout=sp.DEVNULL,stderr=sp.DEVNULL) as proc:
        try:
            while WANT.exists():
                if proc.poll() is not None:
                    report('timeout' if RESULT.read_text() == 'waiting' else 'stopped')
                    while WANT.exists():
                        time.sleep(.25)
                    break
                time.sleep(.25)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=7)
                except sp.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            clear()
            RESULT.unlink(missing_ok=True)


if __name__ == '__main__':
    if (os.geteuid() != 0 or 'kirin_jammy_ram' not in Path('/proc/cmdline').read_text().split()
            or not (ROOT/'radio.py').is_file() or len(Path('/proc/swaps').read_text().splitlines()) != 1
            or not any(row.split()[1:3]==['/','overlay'] for row in Path('/proc/mounts').read_text().splitlines())):
        sys.exit(1)
    try:
        if len(sys.argv)==1:
            serve()
        else:
            hook(sys.argv[1],os.environ)
    except (ValueError,OSError,sp.SubprocessError):
        report('error')
        sys.exit(1)
