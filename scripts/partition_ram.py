"""UOS control for a separate RAM maintenance entry only. Never request reboot."""
import ast
import getpass
from functools import lru_cache
import json
import re
import shlex
import subprocess
import sys

from lab import build, jammy_shape
from lab.build import check
from scripts import jammy_daily_archive as backup, jammy_daily_host as daily
from scripts import jammy_disk_check, partition_plan, system_host, trial_host as host
from scripts.collect import digest
from trial import partition_ram_build as field
from trial.system_build import replace


def check_offline(ssh, cwd):
    check(sys.stdin.isatty(), 'interactive terminal required')
    partition_plan.original()
    src = (host.BASE/'probes/partition-offline.py').read_text(encoding='utf8')
    compile(src,'partition-offline','exec')
    command = ("grep -qw kirin_data_check /proc/cmdline && "+daily.inspect_boot.SUDO+
               "-- /usr/bin/python3 -ISB -c "+shlex.quote(src)+" "+digest(partition_plan.archived()))
    check(len(command)<7600, 'check length')
    pw = getpass.getpass('Ubuntu sudo (hidden): ')
    result = subprocess.run([*ssh,command], cwd=cwd, input=pw.encode()+b'\n',
                            capture_output=True, timeout=1890)
    check(result.returncode==0 and result.stdout.strip()==
          b'PASS offline Data check only. Not a backup or a shrink authorization.',
          'Offline check did not pass. Stop before any writes.')
    print('Read-only Data check passed. Offline backup still needed.')


def verify_table(runner):
    probe = """
import hashlib,os
from pathlib import Path
disk=Path('/sys/class/block/sdd')
if (int((disk/'queue/logical_block_size').read_text())!=4096 or
    int((disk/'size').read_text())*512!=510740398080 or Path('/dev/sdd8').exists()):
    raise SystemExit(1)
with open('/dev/sdd','rb',buffering=0) as f:
    front=f.read(24576)
    f.seek(510740398080-20480)
    tail=f.read(20480)
print('KIRIN-GPT',hashlib.sha256(front+tail).hexdigest())
"""
    answer = runner(daily.inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(probe))
    rows = [line for line in answer.splitlines() if line.startswith(b'KIRIN-GPT')]
    check(rows == [b'KIRIN-GPT '+digest(partition_plan.archived()).encode()], 'live GPT changed')
    print('Live GPT matches the encrypted copy.', flush=True)


def menu(old):
    head, daily_entry, other = old.split(b'menuentry ')
    check(old.endswith(b'\n') and b'Ubuntu 24.04 GNOME Desktop' in other, 'two-entry menu')
    entry = b'menuentry '+daily_entry
    for before, after in ((b'Ubuntu 22.04 Daily', b'Ubuntu 22.04 Maintenance RAM'),
                          (b"'kirin-daily'", b"'kirin-data-check'"),
                          (field.daily.FLAGS.encode(), field.FLAGS.encode()),
                          (b'/kirin-daily.gz', b'/kirin-data-check.gz')):
        entry = replace(entry, before, after)
    check(entry.count(b' noresume ') == 1 and b'initrd /kirin-ubuntu-net.gz /kirin-data-check.gz' in entry
          and b'kirin_daily' not in entry and b'resume=' not in entry and b'set default' not in entry
          and len(old+entry) < 8192, 'unsafe maintenance entry')
    return old+entry


def program(source):
    src = source[:source.index('def wired(')]
    src += (host.BASE/'trial/partition_menu.py').read_text(encoding='utf8')
    src += '\n'+source[source.index('if __name__ =='):]
    compact = re.sub(r'^ +', lambda m: ' '*(len(m[0])//4), src, flags=re.M)
    check(ast.dump(ast.parse(src)) == ast.dump(ast.parse(compact)), 'remote changes')
    check(len(shlex.quote(compact)) < 7800, 'command length')
    return compact


@lru_cache(maxsize=1)
def prepare(folder):
    check(folder.parent.resolve() == host.LOGS.resolve() and (folder/'boot.dpapi').is_file(), 'stock')
    partition_plan.original()
    ev = json.loads((build.LAB.parent/'evidence/jammy-daily.json').read_text())
    hashes = ev['backup']['accepted_encrypted_readback'].copy()
    old = backup.unseal('daily-menu', hashes.pop('daily-menu'))
    updated = menu(old)
    base = field.daily.old.ram.native.system.home.base()
    check(digest(base) == hashes['kirin-ubuntu-net.gz'], 'network base')
    manifest = json.loads(backup.unseal('manifest', backup.MANIFEST))
    device = json.loads(system_host.MANIFEST.read_text())['device']
    check(device['disk']=='sdd' and device['parts']==field.daily.old.ram.native.system.home.PARTS, 'device')
    cfg = dict(device, bytes=jammy_shape.PIN[0], sha256=jammy_shape.PIN[1])
    addon = field.pack(*field.parts(cfg, base))
    def describe(raw):
        return dict(size=len(raw), sha256=digest(raw))
    spec = dict(keep=hashes, stock=manifest['stock'], before=describe(old),
                menu=describe(updated), image=describe(addon))
    check(len(json.dumps(spec))<8100 and spec['before']==ev['menu'], 'menu record')
    return spec, addon, updated


def run(mode):
    check(mode in ('plan', 'install', 'verify', 'remove'), 'mode')
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    spec, addon, updated = prepare(folder)
    host.remote_program('partition-ram')
    print('RAM addon bytes', len(addon), 'menu bytes', len(updated), flush=True)
    if mode == 'plan':
        return
    target, secret = jammy_disk_check.login()
    runner = daily.inspect_boot.command_runner(target,secret,timeout=360)
    host.verify_return(runner,folder)
    verify_table(runner)
    if mode == 'install':
        check(daily.profile(runner), 'Daily profile required')
        daily.ram.transfer(target,secret,'check',spec['before']['sha256'])
        for name, data in [('maintenance-v1',addon), ('maintenance-menu-v1',updated)]:
            backup.seal(name,data,digest(data))
    host.operate(target,secret,mode,folder,'partition-ram')
    if mode == 'install':
        host.operate(target,secret,'verify',folder,'partition-ram')
    print('No reboot requested.')


if __name__ == '__main__':
    from scripts import partition_ram
    partition_ram.run(sys.argv[1])
