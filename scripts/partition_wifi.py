"""Deliver only the reviewed Independent Wi-Fi update via the paired SSH client."""
import getpass
import hashlib
from pathlib import Path
import shlex
import subprocess
import sys

from scripts import inspect_boot, partition_stage


def payload(restore):
    def read(name):
        return (Path(__file__).resolve().parents[1]/'trial'/name).read_bytes().replace(b'\r\n', b'\n')
    args = read('partition_wifi.py'), read('nearby.py'), restore
    code = read('wifi_update.py') + b'\nrun' + repr(args).encode() + b'\n'
    compile(code, 'wifi-update', 'exec')
    return code


def send(ssh, cwd, restore):
    if not sys.stdin.isatty():
        raise SystemExit('interactive terminal required')
    code = payload(restore)
    remote = ('grep -qw kirin_partition /proc/cmdline && '+inspect_boot.SUDO+
              '-- /usr/bin/python3 -ISBu -c '+shlex.quote(partition_stage.BOOTSTRAP)+' '+
              hashlib.sha256(code).hexdigest()+' '+str(len(code)))
    auth = getpass.getpass('Independent sudo (hidden): ').encode()+b'\n'
    result = subprocess.run([*ssh, remote], cwd=cwd, input=auth+code, timeout=120)
    del auth
    if result.returncode:
        raise SystemExit('inspect update state before retrying')
