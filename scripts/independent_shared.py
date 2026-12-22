"""Provision the Independent Shared folder over a pinned session after backup."""
import getpass
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

from lab.build import check
from scripts import independent_backup as backup, inspect_boot, system_host
from scripts.partition_stage import BOOTSTRAP

BASE = Path(__file__).resolve().parents[1]/'trial/independent'


def enrollment(name):
    check(re.fullmatch(r'backup-[a-z0-9_]+', name), 'use the private backup directory name')
    folder = backup.ROOT/name
    check(folder.resolve() == folder and folder.is_dir(), 'not a backup directory')
    verified = json.loads(backup.archive.unseal(folder/'streams-verified.dpapi'))
    expected, table = backup.enrollment()
    check(verified['format'] == backup.VERSION and verified['expected'] == expected
          and backup.archive.unseal(folder/'gpt-eight.dpapi') == table
          and [s['number'] for s in verified['volumes']] == list(backup.ORDER), 'backup mismatch')
    for item in verified['volumes']:
        n = item['number']
        check(item['size'] == expected['parts'][n-1][1]*512 and
              re.fullmatch('[0-9a-f]{64}', item['decoded_sha256']) and
              len(list(folder.glob(f'{n}-*.dpapi'))) == item['count'] > 0, 'missing backup parts')
    cfg = json.loads(system_host.MANIFEST.read_bytes())['device']
    check(cfg['parts'][:4] == expected['parts'][:4] and cfg['parts'][5:] == expected['parts'][5:7]
          and cfg['parts'][4][0] == expected['parts'][4][0] and cfg['disk'] == 'sdd', 'Data enrollment')
    return dict({k: cfg[k] for k in ('disk', 'anchor', 'data', 'swap')},
                parts=expected['parts'], volume=expected['volume'], table=expected['table'],
                sectors=510740398080//512)


def payload(cfg, apply):
    def read(name):
        return (BASE/name).read_bytes().replace(b'\r\n', b'\n')
    program, unit = read('shared.py'), read('storage/kirin-shared.service')
    code = program.split(b"if __name__ == '__main__':")[0] + read('shared_setup.py')
    code += b'\nsetup' + repr((cfg, program, unit, apply)).encode() + b'\n'
    compile(code, 'independent-shared', 'exec')
    return code


def send(ssh, cwd, name, apply):
    check(sys.stdin.isatty(), 'interactive password input required')
    code = payload(enrollment(name), apply)
    command = ('grep -qw kirin_partition /proc/cmdline && ' + inspect_boot.SUDO +
               '-- /usr/bin/python3 -ISBu -c ' + shlex.quote(BOOTSTRAP) + ' ' +
               backup.sha(code) + ' ' + str(len(code)))
    auth = getpass.getpass('Independent shared sudo (hidden): ').encode() + b'\n'
    p = subprocess.run([*ssh, command], cwd=cwd, input=auth+code, timeout=180, capture_output=True)
    del auth
    for line in p.stdout.splitlines():
        if line in (b'SHARED-PREFLIGHT-OK', b'SHARED-UOS-LINK-OK', b'SHARED-OPEN-OK'):
            print(line.decode())
    expected = b'SHARED-OPEN-OK' if apply else b'SHARED-PREFLIGHT-OK'
    if p.returncode or p.stdout.strip().splitlines()[-1:] != [expected]:
        for line in p.stderr.splitlines():
            if line.startswith(b'RuntimeError: ') and len(line) < 140:
                print(line.decode(errors='replace'))
            if line.startswith(b'  File "kirin-stage", line '):
                print(line.decode(errors='replace')[:85])
        raise SystemExit('Inspect current state before any further action')
