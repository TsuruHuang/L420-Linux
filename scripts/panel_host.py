"""Append one offline RAM-only option to the exact verified linked menu."""
import json

from lab import panel_check
from lab.build import check
from scripts import trial_host as host
from scripts.collect import digest
from trial import panel_build as panel


def extend(current, terminal):
    check(current.startswith(terminal) and terminal.count(b'menuentry ') == 1, 'terminal prefix')
    entry = terminal[terminal.index(b'menuentry '):]
    for before, after in [
            (b'Ubuntu 24.04 Terminal', b'Ubuntu 24.04 Panel Test'),
            (b"'kirin-ram'", b"'kirin-panel'"),
            (panel.TERMINAL_FLAGS.encode(), panel.FLAGS.encode()),
            (b'initrd /kirin-ubuntu-ram.gz', b'initrd /kirin-ubuntu-ram.gz /kirin-panel.gz')]:
        check(entry.count(before) == 1, 'terminal menu changed')
        entry = entry.replace(before, after)
    check(len(current+entry) < 8192 and not any(
        forbidden in entry for forbidden in (b'kirin_home', b'kirin_system', b'kirin_remote',
                                              b'kirin_ethernet', b'kirin_qemu', b'resume=')), 'panel menu')
    return current+entry


def prepare(folder):
    info, _, current = host.prepare_trial(folder, 'linked')
    terminal, _, first = host.prepare_trial(folder, 'terminal')
    verified = json.loads((host.BASE/'evidence/system.json').read_text(encoding='utf8'))['linked']['operations'][-1]
    check(verified['mode'] == 'verify' and verified['stock_verified'] and
          all(verified[k] == info[k] for k in ('menu', 'image')) and
          terminal['image']['sha256'] == info['offline']['image']['sha256'], 'linked baseline')
    menu = extend(current, first)
    records = panel.stage.stage()
    image = panel.addon(records)
    report = json.loads(panel.PROOF.read_text())
    check(report == dict(base=terminal['image']['sha256'], addon=digest(image),
                         fixture=digest(panel_check.fixture()), packages=len(records)-1,
                         kernel='generic', driver='fbdev', disk=False, nic=False,
                         libinput=['space', 'move', 'click'], closed=['ESC', 'TIMEOUT', 'FAIL'],
                         framebuffer_pixels=True, tty1_uid=1000),
          'run lab.panel_check on these exact files')
    info['linked_menu'], info['linked_image'] = info['menu'], info['image']
    info['menu'] = dict(size=len(menu), sha256=digest(menu))
    info['image'] = dict(size=len(image), sha256=digest(image))
    return info, image, menu


def prepare_kms(folder):
    from trial import panel_kms
    info, _, old = prepare(folder)
    verified = json.loads((host.BASE/'evidence/display.json').read_text())['panel_trial']['operations'][-1]
    check(verified['mode'] == 'verify' and verified['stock_verified'] and
          all(verified[k] == info[k] for k in ('menu', 'image')), 'original panel changed')
    image = panel_kms.addon()
    expected = json.loads(panel.PROOF.read_text())
    expected.update(driver='modesetting', kms=digest(image), fixture=digest(panel_check.fixture(True)))
    check(json.loads(panel_kms.PROOF.read_text()) == expected, 'run lab.panel_check --kms first')
    menu = old.replace(b'Ubuntu 24.04 Panel Test', b'Ubuntu 24.04 Panel KMS').replace(
        b' /kirin-panel.gz\n', b' /kirin-panel.gz /kirin-panel-kms.gz\n')
    check(menu.count(b'Ubuntu 24.04 Panel KMS') == menu.count(b' /kirin-panel-kms.gz\n') == 1 and
          len(menu) < 8192 and menu[:info['linked_menu']['size']] == old[:info['linked_menu']['size']],
          'panel KMS entry')
    info['panel_menu'], info['panel_image'] = info['menu'], info['image']
    info['menu'] = dict(size=len(menu), sha256=digest(menu))
    info['image'] = dict(size=len(image), sha256=digest(image))
    return info, image, menu


def main():
    """One local password prompt, one install at most. No reboot or automated retry."""
    import argparse
    import getpass
    import re
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument('--kms', action='store_true')
    profiles.add_argument('--desktop', action='store_true')
    parser.add_argument('--install', required=True, metavar='STOCK_BACKUP_FOLDER')
    args = parser.parse_args()
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*', args.target),
          'trusted user@host')
    folder = host.LOGS / args.install
    check(folder.parent.resolve() == host.LOGS.resolve() and (folder/'boot.dpapi').is_file(), 'backup')
    profile = 'desktop' if args.desktop else ('kms' if args.kms else 'panel')
    print('L420', profile, '| verify UOS, add RAM test, verify again. No reboot.')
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
    previous = {'desktop':'kms', 'kms':'panel', 'panel':'linked'}[profile]
    host.operate(args.target, secret, 'verify', folder, previous)
    host.operate(args.target, secret, 'install', folder, profile)
    host.operate(args.target, secret, 'verify', folder, profile)
    print(profile, 'verified. No reboot requested.')


if __name__ == '__main__':
    main()
