"""Run after partition_apps.py in the checked SSH stream, never from the home directory."""
import json
import re

if __name__ != '__main__':
    from trial.partition_apps import (call, check, guard, installed, hashlib, os, Path, subprocess,
                                      sys, tempfile)


def begin(admin, data_check=None):
    check(os.getuid() == (0 if admin else 1000), 'account')
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C', HOME='/nonexistent',
                      DEBIAN_FRONTEND='noninteractive', NEEDRESTART_MODE='l')
    os.chdir('/')
    guard(data_check)


def newer(a, b):
    code = subprocess.call(['dpkg', '--compare-versions', a, 'gt', b], stdin=subprocess.DEVNULL)
    check(code in (0, 1), 'bad version')
    return code == 0


def current_version(db, name):
    versions = [v for k, v in db.items() if k.split(':')[0] == name]
    check(len(versions) < 2, 'multiple architectures')
    return versions[0] if versions else None


def candidates(choices, data_check=None):
    begin(False, data_check)
    db = installed()
    out = {}
    for name, versions in choices.items():
        latest = versions[0]
        for v in versions[1:]:
            if newer(v, latest):
                latest = v
        old = current_version(db, name)
        check(not old or not newer(old, latest), 'refusing downgrade of '+name)
        out[name] = [old, latest]
    print(json.dumps(out))


def validate_apps(text, items):
    actions = {'Inst': set(), 'Conf': set()}
    for row in text.splitlines():
        verb, _, detail = row.partition(' ')
        check(verb not in ('Remv', 'Purg'), 'unexpected removal')
        if verb in actions:
            name = detail.split()[0].split(':')[0]
            check(name in items and name not in actions[verb], 'unexpected app change')
            check(detail.partition('(')[2].split(' ')[0].rstrip(')') == items[name]['version'],
                  'unexpected version '+name)
            actions[verb].add(name)
    check(all(s == set(items) for s in actions.values()), 'incomplete transaction')


def transaction(items, admin, data_check=None):
    begin(admin, data_check)
    before = installed()
    expected = dict(before)
    automatic = set(call('apt-mark', 'showauto').split())
    staging = '/run' if admin else ('/run/user/1000' if data_check else '/tmp')
    with tempfile.TemporaryDirectory(dir=staging, prefix='kirin-deb-') as folder:
        lists = Path(folder)/'lists'
        (lists/'partial').mkdir(parents=True)
        args = ['apt-get', '--no-install-recommends', '--no-remove', '-o', 'Dpkg::Use-Pty=0',
                '-o', 'Dir::State::lists='+str(lists), '-o', 'Dir::Cache::pkgcache=',
                '-o', 'Dir::Cache::srcpkgcache=', '-o', 'Dir::Etc::sourcelist=/dev/null',
                '-o', 'Dir::Etc::sourceparts=-', 'install']
        for name, info in sorted(items.items()):
            check(re.fullmatch('[a-z0-9][a-z0-9+.-]+', name), 'package name')
            old = current_version(before, name)
            check(old == info['old'] and (not old or newer(info['version'], old)), 'state changed')
            dest = Path(folder)/(name + '.deb')
            data = sys.stdin.buffer.read(info['size'])
            check(hashlib.sha256(data).hexdigest() == info['sha'], 'transfer checksum')
            with dest.open('xb') as f:
                f.write(data)
            del data
            dest.chmod(0o644)
            for field, val in [('Package', name), ('Version', info['version']), ('Architecture', info['arch'])]:
                check(call('dpkg-deb', '-f', str(dest), field) == val, 'invalid control record')
            key = name+':'+info['arch']
            check(not old or key in before, 'architecture change')
            expected[key] = info['version']
            args.append(str(dest))
        check(not sys.stdin.buffer.read(1), 'unexpected data')
        os.chmod(folder, 0o755)
        preview = call(*args, '--simulate')
        validate_apps(preview, items)
        for row in preview.splitlines():
            if row.startswith('Inst '):
                print(row[:110], flush=True)
        if not admin:
            return
        check(before == installed(), 'changed during preflight')
        call(*args, '-y')
        check(installed() == expected, 'package state mismatch')
        restore = automatic.intersection(items) - set(call('apt-mark', 'showauto').split())
        if restore:
            call('apt-mark', 'auto', *sorted(restore))
        guard(data_check)
        call('apt-get', '-q', 'check')
        print('Verified offline package changes and clean audit', flush=True)
