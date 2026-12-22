"""Read-only Maintenance RAM backup for the enrolled eight-partition layout."""
import argparse
import getpass
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

from lab.build import check
from scripts import inspect_boot, partition_backup as archive, partition_plan as layout
from scripts.partition_stage import BOOTSTRAP

ORDER = (8, 2, 1)
CURRENT_ORDER = (8, 5, 2, 1)
CURRENT_VERSION = "independent-test22-data-v1"
ROOT = archive.ROOT.parent / 'independent'
VERSION = 'independent-8-v1'
MIN_FREE = 110 << 30
PROBE = archive.HERE / 'probes' / 'independent_backup.py'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def enrollment():
    """Read the post-split enrollment without running any installer or creating files."""
    sources = list(archive.ROOT.glob('offline-*/gpt-eight.dpapi'))
    check(len(sources) == 1, 'expected one enrolled GPT')
    src = sources[0].parent
    check(src.resolve() == src and src.parent == archive.ROOT, 'private source')
    raw = archive.unseal(src / 'gpt-eight.dpapi')
    parts = layout.geometry(raw, 510740398080 // layout.B)
    check(parts == layout.original() and len(parts) == 8, 'unexpected layout')
    target = json.loads(archive.unseal(src / 'target.dpapi'))
    row = layout.ENTRY.unpack_from(raw, 2 * layout.B + 7 * 128)
    check(row[0] == layout.LINUX and row[1] == uuid.UUID(target['guid']).bytes_le and
          str(uuid.UUID(target['volume'])) == target['volume'], 'wrong enrollment')
    menu = archive.unseal(src / 'final-v2.dpapi')
    check(menu.count(b'menuentry ') == menu.count(b' noresume ') == 4 and
          b'kirin-recovery.gz' not in menu and b'resume=' not in menu, 'unexpected menu')
    previous = json.loads((archive.HERE / 'evidence/jammy-daily.json').read_text('utf8'))
    boot = {'/grub/custom.cfg': sha(menu)}
    for name in ('kirin-ubuntu-net.gz', 'kirin-daily.gz', 'kirin-station.gz', 'kirin-reserve.gz'):
        boot['/' + name] = previous['backup']['accepted_encrypted_readback'][name]
    for name in ('kirin-partition.gz', 'kirin-check8.gz', 'kirin-daily8.gz', 'kirin-station8.gz'):
        boot['/' + name] = sha(archive.unseal(src / (name + '.dpapi')))
    check(all(k.encode() in menu for k in boot if k != '/grub/custom.cfg'), 'missing boot path')
    return dict(parts=parts, table=sha(raw), volume=target['volume'], boot=boot), raw


def sender(include_data=False):
    # Reuse the already exercised e2image / zstd framing, retaining the old seven-slot path.
    old = archive.SENDER
    check(old.count('for n in (5,2,1):') == 1 and old.count('if n==5:') == 2, 'sender changed')
    if include_data:
        return old.replace('for n in (5,2,1):', 'for n in (8,5,2,1):').replace('if n==5:', 'if n in (8,5):')
    return old.replace('for n in (5,2,1):', 'for n in (8,2,1):').replace('if n==5:', 'if n==8:')


def live_enrollment():
    """Use the signed-off migration record only after a complete readback."""
    migrations = ROOT.parent/'migration'
    pending = list(migrations.glob('before-*/started.dpapi'))
    if not pending:
        return enrollment()
    from scripts import migration_backup as mb, migration_plan
    ticket, = pending
    folder = ticket.parent
    check((folder/'finished.dpapi').is_file(), 'unfinished migration, inspect offline')
    started = json.loads(archive.unseal(ticket))
    check(archive.unseal(folder/'finished.dpapi') == started['code'].encode(), 'different migration')
    old = mb.metadata(folder)
    target = migration_plan.plan(migration_plan.FULL)
    table = target['table']
    check(started['plan']['session']==old['session'] and started['plan']['new_hash']==sha(table)
          and started['plan']['parts']==target['shared']['parts'], 'wrong migration')
    boot = dict(old['expected']['boot'])
    boot.update({'/'+k:sha(v) for k,v in target['assets'].items()})
    boot['/grub/custom.cfg'] = sha(target['menu'])
    from scripts.daily_retire import active_boot
    boot = active_boot(folder, boot, target['menu'])
    from scripts.noble_compact import current_boot
    boot = current_boot(boot)
    return dict(parts=target['shared']['parts'],table=sha(table),volume=old['expected']['volume'],
                boot=boot,profile='compact-r1',daily_retired='/kirin-daily.gz' not in boot),table


def current_enrollment():
    # The encrypted Test ticket records the installed layer, independent of later builds.
    import ast
    from scripts import migration_plan, test22
    expected, raw = live_enrollment()
    check(expected.get('daily_retired') and expected.get('profile')=='compact-r1',
          'expected current eight-partition layout')
    ticket = ast.literal_eval(archive.unseal(test22.TICKET).decode())
    boot = dict(expected['boot'])
    original = ticket['original']
    extra = test22.extend(original)
    check(ticket['table']==expected['table'] and ticket['extra']==extra and
          boot['/grub/custom.cfg']==ticket['before']==sha(original) and
          ticket['after']==sha(original+extra) and
          all(ticket['files'].get('/boot'+k)==v for k,v in boot.items() if k!='/grub/custom.cfg')
          and re.fullmatch('[0-9a-f]{64}',ticket['layer']), 'Test boot ticket mismatch')
    boot['/grub/custom.cfg']=ticket['after']
    boot['/kirin-test22.gz']=ticket['layer']
    data=migration_plan.plan(migration_plan.FULL)['shared']['data']
    return dict(expected,boot=boot,data=data,include_data=True),raw


def source(expected, collect):
    code = 'import sys, struct, subprocess, hashlib\nexpected=' + repr(expected) + '\n'
    code += PROBE.read_text('utf8') + '\npreflight()\n'
    if expected.get('include_data'):
        code += "_require(_maintenance()['data']==expected['data'],'Data identity')\n"
        code += "_run('/usr/sbin/e2fsck','-fn','/dev/sdd5',timeout=3600)\noffline()\n"
    code += "sys.stdout.buffer.write(b'CHECK8-READY\\n')\nsys.stdout.buffer.flush()\n"
    if collect:
        code += 'check = _require\n' + sender(expected.get('include_data',False))
    code += "\nsys.stdout.buffer.write(b'CHECK8-OK\\n')\n"
    compile(code, 'independent-backup', 'exec')
    return code.encode()


class Decoded:
    """Hash decoded bytes in bounded memory, retaining only a filesystem header."""
    def __init__(self):
        self.header = b''
        self.digest = hashlib.sha256()

    def write(self, data):
        self.digest.update(data)
        self.header += data[:4096 - len(self.header)]
        return len(data)

    def finish(self, number, volume):
        head = self.header
        if number == 1:
            check(head[510:512] == b'\x55\xaa' and head[82:90] == b'FAT32   ' and
                  head[11:13] == b'\0\x10', 'EFI signature')
        else:
            check(number in (2, 5, 8) and head[1080:1082] == b'\x53\xef', 'ext4 signature')
            if number in (5, 8):
                check(head[1128:1144] == uuid.UUID(volume).bytes, 'wrong filesystem identity')
        return self.digest.hexdigest()


def verify_data(folder, specs, expected, initial=False):
    order = CURRENT_ORDER if expected.get('include_data') else ORDER
    check([s['number'] for s in specs] == list(order), 'wrong coverage')
    for s in specs:
        n = s['number']
        check(s['size'] == expected['parts'][n-1][1] * 512 and
              0 < s['count'] <= s['size'] // archive.CHUNK * 2 + 2, 'size or count')
        decoded = Decoded()
        archive.unpack(folder, s, decoded)
        digest = decoded.finish(n, expected['data'] if n==5 else expected['volume'])
        if initial:
            s['decoded_sha256'] = digest
        check(digest == s['decoded_sha256'], 'decoded digest')


def verify(folder):
    check(folder.parent == ROOT and folder.resolve() == folder and
          re.fullmatch(r'backup-[a-z0-9_]+', folder.name), 'invalid archive directory')
    record = json.loads(archive.unseal(folder / 'streams-verified.dpapi'))
    raw = archive.unseal(folder / 'gpt-eight.dpapi')
    expected = record['expected']
    version = CURRENT_VERSION if expected.get('include_data') else VERSION
    check(record['format'] == version and sha(raw) == expected['table'] and
          layout.geometry(raw, 510740398080 // layout.B) == expected['parts'] and
          len(expected['parts']) == 8 and expected['parts'][7][1]*512 ==
          ((48<<30) if expected.get('profile')=='compact-r1' else layout.ROOT_BYTES),
          'wrong archive')
    verify_data(folder, record['volumes'], expected)


def capture(ssh, cwd, collect, *, current=False):
    check(sys.stdin.isatty(), 'interactive terminal required')
    expected, raw = current_enrollment() if current else live_enrollment()
    code = source(expected, collect)
    check(ROOT.resolve() == ROOT and ROOT.is_relative_to(archive.HERE / 'references'), 'destination')
    if collect:
        check(shutil.disk_usage(ROOT.parent).free >= MIN_FREE, 'need 110 GiB free')
        ROOT.mkdir(exist_ok=True)
    cmd = ('grep -qw kirin_data_check /proc/cmdline && test -b /dev/sdd8 && ' + inspect_boot.SUDO +
           '-- /usr/bin/python3 -ISBu -c ' + shlex.quote(BOOTSTRAP) + ' ' + sha(code) + ' ' + str(len(code)))
    secret = getpass.getpass('Maintenance sudo (hidden): ')
    specs = []
    with subprocess.Popen([*ssh, cmd], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        try:
            proc.stdin.write(secret.encode() + b'\n' + code)
            del secret
            proc.stdin.close()
            check(proc.stdout.readline(32) == b'CHECK8-READY\n', 'offline checks failed, no archive started')
            if collect:
                folder = Path(tempfile.mkdtemp(dir=ROOT, prefix='backup-'))
                print('New private archive', folder.name, flush=True)
                archive.seal(folder / 'gpt-eight.dpapi', raw)
                for n in (CURRENT_ORDER if current else ORDER):
                    specs.append(archive.receive(proc.stdout, folder, n, expected['parts'][n-1][1]*512))
            check(proc.stdout.readline(32) == b'CHECK8-OK\n' and not proc.stdout.read(1)
                  and proc.wait(timeout=60) == 0,
                  'incomplete check or transfer, inspect state before retry')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if collect:
        verify_data(folder, specs, expected, initial=True)
        record = dict(format=CURRENT_VERSION if current else VERSION, volumes=specs, expected=expected)
        archive.seal(folder / 'streams-verified.dpapi', json.dumps(record).encode())
        print('Encrypted streams verified. Restore not tested.')
    else:
        print('Eight-partition preflight passed. No backup taken.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', metavar='BACKUP_DIRECTORY_NAME')
    parser.add_argument('--current',action='store_true',help='check Test menu and Data backup inputs locally')
    args = parser.parse_args()
    if args.verify:
        verify(ROOT / args.verify)
    else:
        expected, _ = current_enrollment() if args.current else live_enrollment()
        source(expected, False)
        source(expected, True)
        print('Controller inputs valid. Free GiB:', shutil.disk_usage(ROOT.parent).free >> 30)
