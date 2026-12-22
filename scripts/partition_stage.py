"""Stage a new filesystem only in Maintenance RAM. All real disks remain read-only."""
import getpass
import hashlib
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
from scripts import inspect_boot, partition_plan, partition_ram, toolkit
from scripts.boot_archive import members
from scripts.collect import digest
from lab.build import check
from trial import partition_ram_build as maintenance, jammy_check_build
from trial.system_build import replace

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE/'trial'
BOOTSTRAP = """import sys,hashlib
size=int(sys.argv.pop())
expected=sys.argv.pop()
if not 1<size<1048576: raise SystemExit(2)
code=sys.stdin.buffer.read(size)
if len(code)!=size or hashlib.sha256(code).hexdigest()!=expected: raise SystemExit(3)
exec(compile(code,'kirin-stage','exec'))
"""


def configure(addon):
    # Consume the enrolled, fully assembled login policy. The raw Jammy template
    # predates the networkd OOM fix and the software renderer limits.
    payload = members(addon)[1]['system.tar'][1]
    with tarfile.open(fileobj=io.BytesIO(payload)) as bundle:
        helper = bundle.extractfile(maintenance.KEY).read().replace(b'\r\n',b'\n')
    helper = helper[helper.index(b'def configure(password, encrypted):'):helper.index(b"    cmd('mount','--bind','/dev'")]
    helper = replace(helper, b'def configure(password, encrypted):', b'def configure(password):')
    check(all(name.encode() in helper for name in jammy_check_build.MASKS.split()) and
          b'LP_NUM_THREADS=3' in helper and b'GALLIUM_DRIVER=llvmpipe' in helper, 'incomplete Daily policy')
    helper = helper[:helper.index(b'    def inside(')]+helper[helper.index(b'    check(\'VERSION_ID'):]
    helper += b'    setup_account(password)\n'
    helper = helper.replace(b'jammy-desktop',b'jammy-l420')
    compile(helper,'configure','exec')
    return helper


def controls():
    source = {}
    for name, script in [('codex','daily_local.py'), ('rg','daily_local.py'),
                         ('konline','daily_online.py'), ('kcheck','daily_kcheck.py')]:
        raw = (ROOT/script).read_bytes().replace(b'\r\n',b'\n')
        source[name] = digest(raw)
    return source


def content():
    folder, = [p.parent for p in partition_ram.host.LOGS.glob('*-stock/boot.dpapi')]
    spec, addon, menu = partition_ram.prepare(folder)
    check(partition_ram.backup.unseal('maintenance-v1',digest(addon)) == addon and
          partition_ram.backup.unseal('maintenance-menu-v1',digest(menu)) == menu, 'archive')
    info = dict(daily=spec['keep']['kirin-daily.gz'], tools=toolkit.CODEX_SHA, controls=controls(),
                kssh=(ROOT/'partition_ssh.sh').read_bytes().replace(b'\r\n',b'\n'),
                entry=digest(maintenance.SSH), media=partition_ram.jammy_shape.PIN[1])
    probe = (HERE/'probes/partition-offline.py').read_bytes().replace(b'\r\n',b'\n').split(b'if __name__')[0]
    body = (ROOT/'stage_root.py').read_bytes().replace(b'\r\n',b'\n')
    login_policy = (ROOT/'partition_sssd.py').read_bytes().replace(b'\r\n',b'\n')
    return probe+b'\ninfo='+repr(info).encode()+b'\n'+configure(addon)+b'\n'+login_policy+b'\n'+body


def send(ssh, cwd, code, title):
    check(sys.stdin.isatty(), 'interactive terminal required')
    compile(code,title,'exec')
    partition_plan.original()
    remote = ("grep -qw kirin_data_check /proc/cmdline && "+inspect_boot.SUDO+
              "-- /usr/bin/python3 -ISBu -c "+shlex.quote(BOOTSTRAP)+" "+
              digest(partition_plan.archived())+" "+digest(code)+" "+str(len(code)))
    pw = getpass.getpass('Maintenance sudo (hidden): ')
    with subprocess.Popen([*ssh,remote], cwd=cwd, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        try:
            p.stdin.write(pw.encode()+b'\n'+code)
            del pw
            p.stdin.close()
            last = b''
            for line in p.stdout:
                if line.startswith(b'KIRIN ') and len(line)<150:
                    print(line.decode().strip(),flush=True)
                    last = line.strip()
            check(p.wait(timeout=60)==0 and last==b'KIRIN '+title.encode()+b' verified',
                  'incomplete report, check remote state before continuing')
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


def stage(ssh, cwd):
    send(ssh,cwd,content(),'RAM root')
