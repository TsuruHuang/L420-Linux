"""Freeze exact L420 boot attachments privately, keep the accepted desktop as a fallback."""
import json

from lab.build import check
from scripts import desktop_host, system_host, home_host, trial_host as host
from scripts.collect import digest
from trial import gnome_build as g


def describe(data):
    return dict(size=len(data), sha256=digest(data))


def compact(old):
    check(old.count(b'menuentry ') == 6, 'expected Desktop RAM menu')
    header = old[:old.index(b'menuentry ')]
    desktop = old[old.rindex(b'menuentry '):]
    new = desktop
    for source, target in [
            (b'Ubuntu 24.04 Desktop RAM', b'Ubuntu 24.04 GNOME RAM'),
            (b"'kirin-desktop'", b"'kirin-gnome'"),
            (g.desk.FLAGS.encode(), g.FLAGS.encode()),
            (b'/kirin-desktop.gz\n', b'/kirin-desktop.gz /kirin-gnome.gz\n')]:
        check(new.count(source) == 1, 'desktop template')
        new = new.replace(source, target)
    result = header+desktop+new
    check(len(result) < 8192 and result.count(b'menuentry ') == 2 and
          not any(k in result for k in (b'kirin_system', b'kirin_home', b'kirin_remote', b'kirin_qemu',
                                        b'resume=', b'kirin-ubuntu-ram.gz', b'kirin-ubuntu-lan.gz')),
          'unsafe menu')
    return result


def archive(folder):
    spec, desktop, old = desktop_host.prepare(folder)
    proof = json.loads((host.BASE/'evidence/desktop.json').read_text())['operations'][-1]
    check(proof['stock_verified'] and proof['mode'] == 'verify' and
          all(proof[k] == spec[k] for k in ('image', 'menu')), 'unverified desktop baseline')
    retired = {}
    files = [('custom.cfg', old, spec['menu']['sha256']),
             ('kirin-desktop.gz', desktop, spec['image']['sha256'])]
    for name, body, sha in [
            ('ubuntu-ram', (host.P3/'terminal/kirin-ubuntu-ram.gz').read_bytes(), spec['offline']['image']['sha256']),
            ('ubuntu-lan', (host.P3/'wired/kirin-ubuntu-ram.gz').read_bytes(), spec['previous_lan']),
            ('home', home_host.ADDON.read_bytes(), spec['home_image']['sha256']),
            ('system', system_host.prepare_linked(folder)[1], spec['linked_image']['sha256'])]:
        files.append(('kirin-'+name+'.gz', body, sha))
        retired[name] = describe(body)
    for name, body, key in [
            ('ubuntu-net', g.desk.home_build.base(), 'network_image'),
            ('panel', g.desk.panel_build.addon(g.desk.panel_build.stage.stage()), 'panel_image'),
            ('panel-kms', g.desk.panel_kms.addon(), 'kms_image')]:
        files.append(('kirin-'+name+'.gz', body, spec[key]['sha256']))
    g.RECOVERY.mkdir(parents=True, exist_ok=True)
    for name, data, sha in files:
        path = g.RECOVERY/name
        check(digest(data) == sha, 'unexpected attachment '+name)
        if not path.exists():
            with path.open('xb') as out:
                out.write(data)
        check(digest(path.read_bytes()) == sha, 'Windows recovery copy mismatch '+name)
    spec['retired'] = retired
    spec['desktop_image'], spec['desktop_menu'] = spec.pop('image'), spec.pop('menu')
    return spec, old


def restore(spec):
    data = bytearray()
    for key in ('ubuntu-ram', 'ubuntu-lan', 'home', 'system'):
        body = (g.RECOVERY/('kirin-'+key+'.gz')).read_bytes()
        check(describe(body) == spec['retired'][key], 'invalid archived '+key)
        data.extend(body)
    old = (g.RECOVERY/'custom.cfg').read_bytes()
    check(describe(old) == spec['desktop_menu'], 'invalid archived menu')
    data.extend(old)
    return bytes(data)


def prepare(folder):
    from lab import gnome_check
    spec, old = archive(folder)
    layers = g.bases()
    image = g.addon(g.stage.stage())
    check(json.loads(g.PROOF.read_text()) == gnome_check.report(layers, image), 'test GNOME first')
    menu = compact(old)
    spec.update(menu=describe(menu), image=describe(image))
    check(len(json.dumps(spec)) < 8190, 'spec too long')
    return spec, image, menu


def prepare_tools(folder):
    from lab import gnome_check
    from trial import gnome_tools
    spec, gnome, old = prepare(folder)
    last = json.loads((host.BASE/'evidence/gnome.json').read_text())['operations'][-1]
    check(last['profile'] == 'gnome' and last['mode'] == 'verify' and last['stock_verified']
          and all(last[k] == spec[k] for k in ('image','menu')), 'GNOME baseline')
    image = gnome_tools.addon()
    check(json.loads(gnome_tools.PROOF.read_text()) == gnome_check.tools_report(g.bases(), gnome, image),
          'test GNOME first')
    anchor = b' /kirin-gnome.gz\n'
    check(old.count(anchor) == 1, 'unexpected GNOME menu')
    menu = old.replace(anchor, b' /kirin-gnome.gz /kirin-gnome-tools.gz\n')
    spec['gnome_image'], spec['gnome_menu'] = spec['image'], spec['menu']
    spec.update(menu=describe(menu), image=describe(image))
    return spec, image, menu


def prepare_debug(folder):
    from lab import gnome_check
    from trial import gnome_debug as debug
    spec, tools, old = prepare_tools(folder)
    last = json.loads((host.BASE/'evidence/gnome.json').read_text())['tools']['operations'][-1]
    check(last['profile'] == 'gnome-tools' and last['mode'] == 'verify' and last['stock_verified']
          and all(last[k] == spec[k] for k in ('image','menu')), 'tools baseline')
    image = debug.addon()
    proof = json.loads(debug.PROOF.read_text())
    check(proof == gnome_check.debug_report(g.bases(), g.addon(g.stage.stage()), tools, image), 'debug proof')
    anchor = b' /kirin-gnome-tools.gz\n'
    check(old.count(anchor) == 1, 'tools menu')
    menu = old.replace(anchor, anchor[:-1]+b' /kirin-gnome-debug.gz\n')
    spec['tools_image'], spec['tools_menu'] = spec['image'], spec['menu']
    spec.update(menu=describe(menu), image=describe(image))
    check(len(json.dumps(spec)) < 8190, 'spec length')
    return spec, image, menu


def main():
    import argparse
    import getpass
    import re
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('mode', choices=('install', 'verify', 'remove'))
    parser.add_argument('backup')
    layers = parser.add_mutually_exclusive_group()
    layers.add_argument('--tools', action='store_true')
    layers.add_argument('--debug', action='store_true')
    args = parser.parse_args()
    folder = host.LOGS/args.backup
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*', args.target)
          and folder.parent.resolve() == host.LOGS.resolve() and (folder/'boot.dpapi').is_file(), 'target')
    print('L420 GNOME RAM', args.mode, '| project boot attachments only. No reboot.')
    secret = getpass.getpass('UOS password (hidden): ')
    check(secret and '\n' not in secret and '\r' not in secret, 'invalid input')
    run = host.boot.command_runner(args.target, secret)
    check(host.boot.inventory(run, list_files=False)['all_rule_observed'], 'access')
    facts = run("""export LC_ALL=C
grep -Eiq '^ID="?uos"?$' /etc/os-release || exit 1
test "$(findmnt -nro SOURCE /)" = /dev/sdd3 || exit 1
test "$(cat /sys/class/graphics/fb0/name)" = hisidrmfb || exit 1
test "$(cat /sys/class/drm/card0-eDP-1/status)" = connected || exit 1
test "$(head -1 /sys/class/drm/card0-eDP-1/modes)" = 2160x1440 || exit 1
echo KIRIN-UOS-PANEL
""")
    check(b'KIRIN-UOS-PANEL' in facts.splitlines(), 'unexpected UOS or display')
    previous, current = ('gnome', 'gnome-tools') if args.tools else ('desktop', 'gnome')
    if args.debug:
        previous, current = 'gnome-tools', 'gnome-debug'
    if args.mode == 'install':
        host.operate(args.target, secret, 'verify', folder, previous)
    host.operate(args.target, secret, args.mode, folder, current)
    if args.mode != 'verify':
        host.operate(args.target, secret, 'verify', folder, previous if args.mode == 'remove' else current)
    print('Verified. No reboot requested.')


if __name__ == '__main__':
    # A separate Windows console closes on exit. Expose only a short classification
    # to its parent, never the password, SSH command, or remote output.
    try:
        main()
    except SystemExit as exc:
        if isinstance(exc.code, int):
            raise
        reasons = ['permission denied', 'incorrect password', 'host key verification failed',
                   'not allowed', 'timed out', 'unclassified']
        raise SystemExit(next((20+i for i, reason in enumerate(reasons)
                               if reason in str(exc)), 26)) from None
    except (ValueError, OSError, EOFError) as exc:
        reasons = ['target', 'invalid input', 'access', 'unexpected UOS or display',
                   'incomplete status', 'operation failed', 'test GNOME first']
        print('Stopped before completion:', type(exc).__name__)
        raise SystemExit(next((30+i for i, reason in enumerate(reasons)
                               if reason in str(exc)), 39)) from None
