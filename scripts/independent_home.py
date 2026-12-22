"""Add a reversible UOS Home view to an enrolled Independent desktop."""
import getpass
import json
import shlex
import subprocess
import sys

from lab.build import check
from scripts import independent_backup as ib, independent_shared, inspect_boot
from scripts.partition_stage import BOOTSTRAP


def inputs():
    from scripts import migration_backup as mb, migration_plan as mp
    current, _ = ib.live_enrollment()
    check(current.get('profile') == 'compact-r1', 'expected the verified post-migration layout')
    finished, = mb.ROOT.glob('before-*/finished.dpapi')
    folder = finished.parent
    previous = mb.metadata(folder)
    record = json.loads(mb.archive.unseal(folder/'uos-home.dpapi'))
    cfg = dict(mp.plan(mp.FULL)['shared'], inode=previous['identities']['shared_inode'])
    check(record['table'] == cfg['table'] == current['table'] and cfg['parts'] == current['parts']
          and set(record) == {'parent','home','ubuntu','table'}
          and all(type(record[k]) is int and record[k] > 2 for k in ('parent','home','ubuntu'))
          and len({record['parent'],record['home'],cfg['inode'],cfg['anchor']}) == 4, 'home identity')
    return record, cfg


def payload(record, cfg, apply):
    def read(name):
        return (independent_shared.BASE/name).read_bytes().replace(b'\r\n', b'\n')
    program = read('uos_home.py')
    unit = read('storage/kirin-uos-home.service')
    record = dict(record, library=ib.sha(read('shared.py')))
    code = program.split(b"if __name__ == '__main__':")[0] + read('uos_home_setup.py')
    code += b'\ninstall' + repr((record, cfg, program, unit, apply)).encode() + b'\n'
    compile(code, 'home-view', 'exec')
    return code


def send(ssh, cwd, apply):
    check(sys.stdin.isatty(), 'interactive console only')
    code = payload(*inputs(), apply)
    cmd = ('grep -qw kirin_partition /proc/cmdline && '+inspect_boot.SUDO+
           '-- /usr/bin/python3 -ISBu -c '+shlex.quote(BOOTSTRAP)+' '+ib.sha(code)+' '+str(len(code)))
    secret = getpass.getpass('Ubuntu home setup (hidden): ')
    proc = subprocess.run([*ssh,cmd], input=secret.encode()+b'\n'+code, cwd=cwd,
                          capture_output=True, timeout=180)
    del secret
    allowed = (b'HOME preflight passed', b'HOME installed and checked')
    report = [row for row in proc.stdout.splitlines() if row in allowed]
    for row in report:
        print(row.decode(), flush=True)
    if proc.returncode or report != list(allowed[:1+int(apply)]):
        for line in proc.stderr.splitlines():
            if line.startswith((b'  File "kirin-stage", line ', b'RuntimeError: ')):
                print(line.decode(errors='replace')[:85])
        raise SystemExit('Inspect state before any further change')
