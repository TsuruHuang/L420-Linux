"""Preview on the reference. Upgrade only package-managed Jammy components."""
import getpass
import json
import shlex
import subprocess
import sys

from scripts import kirin_packages as pkg


def select(request, mode):
    pkg.require(mode in ('kirin-plan','kirin-upgrade'), 'mode')
    if request == ['all']:
        request = [k for k in pkg.VERSIONS if k != 'device']
    pkg.require(request and len(set(request)) == len(request)
                and set(request) <= pkg.VERSIONS.keys(), 'select named components or all')
    pkg.require('device' not in request or mode == 'kirin-plan', 'firmware requires enrollment')
    return sorted(request)


def assemble(groups, selected, baseline, apply):
    result = {}
    for key in selected:
        name = pkg.PREFIX+key
        version = pkg.VERSIONS[key]
        old = baseline[name][0]
        pkg.require(not apply or (key!='device' and (old or key not in pkg.LEGACY)),
                    'legacy manual installation: preview only')
        if old == version:
            continue
        raw = pkg.deb(key, groups[key], version)
        info = dict(sha=pkg.digest(raw), size=len(raw), arch='arm64', version=version, old=old)
        result[name] = info, raw
    return result


def send(ssh, cwd, request, mode, pin):
    from scripts import inspect_boot, partition_stage
    selected = select(request, mode)
    if 'device' in selected:
        groups = pkg.components(pkg.collect(pin))
        pkg.audit(pin, groups)
    else:
        groups = pkg.components()
    source = (pkg.TRIAL/'partition_apps.py').read_text('utf8')+'\n'+(
        pkg.TRIAL/'independent/offline_install.py').read_text('utf8')
    source += '\n'+(pkg.TRIAL/'independent/package_guard.py').read_text('utf8')

    def invoke(statement, body=b'', admin=False):
        code = (source+'\n'+statement+'\n').encode()
        compile(code,'kirin-release','exec')
        prefix = inspect_boot.SUDO+'-- ' if admin else ''
        command = ('grep -qw kirin_partition /proc/cmdline && '+prefix+
                   '/usr/bin/python3 -ISBu -c '+shlex.quote(partition_stage.BOOTSTRAP)+
                   ' '+pkg.digest(code)+' '+str(len(code)))
        auth = b''
        if admin:
            pkg.require(sys.stdin.isatty(),'interactive terminal required')
            auth = getpass.getpass('Independent sudo (hidden): ').encode()+b'\n'
        result = subprocess.run([*ssh,command],cwd=cwd,input=auth+code+body,
                                stdout=subprocess.PIPE,timeout=240)
        del auth
        if result.returncode:
            print(result.stdout.decode(errors='replace')[-900:])
            raise SystemExit('Check dpkg state before any retry')
        return result.stdout.decode()

    choices = {pkg.PREFIX+k:[pkg.VERSIONS[k]] for k in selected}
    baseline = json.loads(invoke('candidates('+repr(choices)+', package_data)'))
    for name,(old,new) in baseline.items():
        print(name,old or 'unmanaged','->',new,flush=True)
    apply = mode == 'kirin-upgrade'
    items = assemble(groups, selected, baseline, apply)
    if not items:
        return
    specs = {name:data[0] for name,data in items.items()}
    body = b''.join(items[name][1] for name in sorted(items))
    pkg.require(len(body) < 32<<20, 'bundle size')
    assets = {path:(mode,pkg.digest(raw)) for key in selected if pkg.PREFIX+key in items
              for path,(mode,raw) in groups[key].items()}
    print(invoke('inspect_delivery('+repr(specs)+','+repr(assets)+')',body),flush=True)
    print(invoke('transaction('+repr(specs)+', False, package_data)',body),flush=True)
    if apply:
        by_name = {pkg.PREFIX+k:sorted(groups[k]) for k in selected if pkg.PREFIX+k in items}
        statement = ('verify_destinations('+repr(specs)+','+repr(by_name)+')\n'
                     'transaction('+repr(specs)+', True, package_data)\n'
                     'verify_contents('+repr(assets)+')')
        print(invoke(statement,body,True),flush=True)
