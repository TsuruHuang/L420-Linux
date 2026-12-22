"""Windows controller for the internal RAM-only trial. Opaque private copies stay in logs/."""
import argparse
import getpass
import json
import re
import sys
import tarfile
import io
import os
import shlex
import subprocess
from pathlib import Path

if __package__:
    from . import inspect_boot as boot, collect
else:
    import inspect_boot as boot, collect

BASE = collect.ROOT
P3 = BASE / "references/p3"
LOGS = BASE / "logs"
BASELINE = json.loads((BASE / "evidence/boot.json").read_text(encoding="utf8"))['verified_files']


def require(test, reason):
    if not test:
        raise ValueError(reason)


def protect(files, folder):
    import win32crypt
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as archive:
        for path, data in files.items():
            entry = tarfile.TarInfo(path.lstrip('/'))
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    blob = win32crypt.CryptProtectData(buf.getvalue(), "Kirin local boot backup", None, None, None, 1)
    with (folder / "boot.dpapi").open("xb") as dest:
        dest.write(blob)
    require(unseal(folder) == files, "backup readback mismatch")


def unseal(folder):
    import win32crypt
    _, data = win32crypt.CryptUnprotectData((folder / 'boot.dpapi').read_bytes(), None, None, None, 1)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        out = {'/' + m.name: archive.extractfile(m).read() for m in archive if m.isfile()}
    require({p: {'bytes': len(b), 'sha256': collect.digest(b)} for p, b in out.items()} == BASELINE,
            'backup hashes mismatch')
    return out


def preflight(run):
    inventory = boot.inventory(run)
    require(inventory['all_rule_observed'], 'admin authorization not verified')
    require("custom.cfg" not in inventory["visible"]["/boot/grub"], "existing custom menu")
    files = boot.read_checked(run)
    require({p: {'bytes': len(b), 'sha256': collect.digest(b)} for p, b in files.items()} == BASELINE,
            'stock boot files changed since the last check')
    folder = LOGS / (collect.timestamp() + '-stock')
    folder.mkdir(mode=0o700)
    protect(files, folder)
    print("Encrypted backup checked:", folder.name)
    lines = run("""export LC_ALL=C
df -B1 /boot /data / | awk 'NR>1 {print "free", $6, $4}'
findmnt -nro TARGET,FSTYPE,OPTIONS /boot
cat /sys/class/tty/console/active
for port in /sys/class/power_supply/*/online; do
  test ! -r "$port" || echo "online $(cat "$port")"
done
for port in /sys/class/power_supply/*/capacity; do
  test ! -r "$port" || echo "battery $(cat "$port")"
done
for n in grub-script-check grub-editenv grub-reboot mokutil; do command -v "$n" || echo missing; done
for n in /sys/class/net/*; do echo "link $(basename "$n") $(cat "$n/operstate")"; done
cat /sys/class/graphics/fb0/name /sys/class/graphics/fb0/virtual_size
mokutil --sb-state
cat /proc/uptime
lsblk -nro NAME,LABEL,SIZE | awk '$2~/^(Boot|Roota|Rootb|_dde_data|Backup|SWAP)$/ {print $1,$2,$3}'
""").decode('utf8','replace')
    (folder / 'state.log').write_text(lines, encoding="utf8")
    print(lines)
    return folder


def trial_menu(files, profile='systemd'):
    """Derive board-specific parameters from the pinned factory menu, with no user-supplied text."""
    cfg = files[boot.MENU]
    require(collect.digest(cfg) == BASELINE[boot.MENU]['sha256'], 'unexpected menu')
    lines = cfg.decode().splitlines()
    kernel = lines[134].split()
    require(kernel[:2] == ['linux', boot.KERNEL[5:]], 'kernel path changed')
    drop = {'root', 'resume', 'systemd.force-hibernate', 'fsck.repair', 'fsck.mode', 'quiet', 'splash',
            'plymouth.ignore-serial-consoles', 'loglevel', 'ro'}
    keep = [s for s in kernel[2:] if s.split('=')[0] not in drop]
    from trial.build import FLAGS, TERMINAL_FLAGS, LAN_FLAGS
    if profile == 'network':
        from trial.network_build import FLAGS as NET_FLAGS
        old = trial_menu(files,'wired')
        menu = old.replace(b'Ubuntu 24.04 Ethernet',b'Ubuntu 24.04 Network').replace(
            LAN_FLAGS.encode(), NET_FLAGS.encode()).replace(b'/kirin-ubuntu-lan.gz',b'/kirin-ubuntu-net.gz')
        require(menu.count(b'menuentry ')==2 and menu.count(b'kirin_remote')==1 and
                menu.startswith(trial_menu(files,'terminal')) and b'kirin_qemu' not in menu,'network menu')
        return menu
    if profile == 'wired':
        previous = trial_menu(files, 'terminal')
        extra = previous[previous.index(b'menuentry '):].replace(
            b'Ubuntu 24.04 Terminal', b'Ubuntu 24.04 Ethernet').replace(
            b"'kirin-ram'", b"'kirin-lan'").replace(
            TERMINAL_FLAGS.encode(), LAN_FLAGS.encode()).replace(
            b'/kirin-ubuntu-ram.gz',b'/kirin-ubuntu-lan.gz')
        require(b'kirin_ethernet' in extra and b'kirin_qemu' not in extra
                and b'/kirin-ubuntu-lan.gz' in extra, 'wired menu')
        return previous + extra
    require(profile in ('systemd','terminal'), 'profile')
    flags = TERMINAL_FLAGS if profile == 'terminal' else FLAGS
    title = 'Ubuntu 24.04 Terminal' if profile == 'terminal' else 'Ubuntu 24.04 RAM Trial'
    cmd = ' '.join(kernel[:2] + keep + ['console=tty0', 'loglevel=4', flags])
    require(not any(w.startswith(('root=UUID', 'resume=', 'fsck.', 'systemd.force-hibernate='))
                    for w in cmd.split()) and len(cmd) < 1600, 'unsafe command line')
    return '\n'.join([
        '# Kirin RAM trial. Factory menu and default remain intact.',
        'set timeout_style=menu', 'set timeout=20',
        f"menuentry '{title}' --class gnu-linux --class os $menuentry_id_option 'kirin-ram' {{",
        *lines[123:134],
        "    echo 'Loading Ubuntu into memory. Please wait ...'",
        '    ' + cmd, '    initrd /kirin-ubuntu-ram.gz', '    boot', '}', ''
    ]).encode()


def prepare_trial(folder, profile='systemd'):
    require(folder.parent.resolve() == LOGS.resolve(), "private backup directory")
    if profile=='partition-ram':
        from scripts.partition_ram import prepare
        return prepare(folder)
    if profile=='jammy-daily':
        from scripts.jammy_daily_host import prepare
        return prepare(folder)
    if profile=='jammy-close':
        from scripts.jammy_close_host import prepare
        return prepare(folder)
    if profile=='jammy-disk':
        from scripts.jammy_disk_host import prepare
        return prepare(folder)
    if profile=='jammy-retry':
        from scripts.jammy_retry_host import prepare
        return prepare(folder)
    if profile=='jammy-lease':
        from scripts.jammy_lease_host import prepare
        return prepare(folder)
    if profile=='jammy-ready':
        from scripts.jammy_ready_host import prepare
        return prepare(folder)
    if profile=='jammy-fix':
        from scripts.jammy_fix_host import prepare
        return prepare(folder)
    if profile=='jammy-response':
        from scripts.jammy_response_host import prepare
        return prepare(folder)
    if profile=='jammy-ram':
        from scripts.jammy_ram_host import prepare
        return prepare(folder)
    if profile=='jammy-watch':
        from scripts.jammy_host import prepare
        return prepare(folder)
    if profile=='noble-watch':
        from scripts.l420_watch_host import prepare
        return prepare(folder)
    if profile=='noble':
        from scripts.l420_host import prepare
        return prepare(folder)
    if profile=='reserve':
        from scripts.reserve_host import prepare
        return prepare(folder)
    if profile=='station':
        from scripts.station_host import prepare
        return prepare(folder)
    if profile=='gnome-debug':
        from scripts.gnome_host import prepare_debug
        return prepare_debug(folder)
    if profile=='gnome-tools':
        from scripts.gnome_host import prepare_tools
        return prepare_tools(folder)
    if profile=='gnome':
        from scripts.gnome_host import prepare
        return prepare(folder)
    if profile=='desktop':
        from scripts.desktop_host import prepare
        return prepare(folder)
    if profile=='kms':
        from scripts.panel_host import prepare_kms
        return prepare_kms(folder)
    if profile=='panel':
        from scripts.panel_host import prepare
        return prepare(folder)
    if profile=='linked':
        from scripts.system_host import prepare_linked
        return prepare_linked(folder)
    if profile=='link':
        from scripts.system_host import prepare_link
        return prepare_link(folder)
    if profile=='compare':
        from scripts.system_host import prepare_compare
        return prepare_compare(folder)
    if profile in ('managed','warm'):
        from scripts.system_host import prepare_managed
        return prepare_managed(folder,warm=profile=='warm')
    if profile=='guard':
        from scripts.system_host import prepare_guard
        return prepare_guard(folder)
    if profile=='system2':
        from scripts.system_host import prepare_update
        return prepare_update(folder)
    if profile=='system':
        from scripts.system_host import prepare
        return prepare(folder)
    if profile=='home':
        from scripts.home_host import prepare
        return prepare(folder)
    files = unseal(folder)
    updated = profile == 'network2'
    menu = trial_menu(files, 'network' if updated else profile)
    if profile=='network' or updated:
        from trial.network_build import DIR, OUT, CANDIDATE, identity, records
        old = json.loads((BASE/'evidence/wired.json').read_text())
        before = old['target']['custom_menu']
        require(collect.digest(trial_menu(files,'wired'))==before['sha256'],'old menu')
        cache=CANDIDATE if updated else DIR
        report=json.loads((cache/'built.json').read_text())
        image=(cache/OUT.name).read_bytes()
        image_hash=collect.digest(image)
        require(image_hash==report['image_sha256'] and len(image)==report['size'] and
                collect.digest(identity()[1])==report['client_public_sha256'], 'unknown network image')
        for k in ('generic','aws'):
            proof=json.loads((cache/(k+'.json')).read_text())
            require(proof['image_sha256']==image_hash and proof['ssh_uid']==1000 and
                    proof['exit_reboot'] and proof['wireless_tools'] and proof['scp_roundtrip'],'simulation')
            if updated:
                require(proof['delayed_ipv4'] and proof['hisi_loaded'],'missing compatibility tests')
        earlier=json.loads((BASE/'evidence/terminal.json').read_text())
        spec={'stock':BASELINE,'image':{'size':len(image),'sha256':image_hash},
              'menu':{'size':len(menu),'sha256':collect.digest(menu)},
              'offline':{'image':{'sha256':earlier['image_sha256']},'menu':before},
              'previous_lan':old['image_sha256']}
        if updated:
            original=records('network.json')
            require(original['menu']==spec['menu'] and original['image']['sha256']==collect.digest(OUT.read_bytes()),
                    'previous network image or menu changed')
            spec['previous_net']=original['image']
        return spec,image,menu
    cache = P3 / profile if profile in ('terminal','wired') else P3
    report = json.loads((cache / 'tested.json').read_text())
    image = (cache / 'kirin-ubuntu-ram.gz').read_bytes()
    evidence = profile + '.json' if profile in ('terminal','wired') else 'trial.json'
    require(report['image_sha256'] == json.loads((BASE/'evidence'/evidence).read_text())['image_sha256'],
            'unexpected tested image')
    require(collect.digest(image) == report['image_sha256'] and len(image) == report['size'], 'changed image')
    require(len(report['simulations']) == 2 and all(m['python_as_uid'] == 1000 and m['returncode'] == 0
            for m in report['simulations']), 'untested payload')
    if profile in ('terminal','wired'):
        require(report['timeout_check']['no_input_reboot'] is True, 'timeout not tested')
    info = {'stock': BASELINE, 'image': {'size':len(image), 'sha256':collect.digest(image)},
            'menu': {'size':len(menu), 'sha256':collect.digest(menu)}}
    if profile == 'wired':
        require(all(m['isolated_dhcp_and_route'] for m in report['simulations']) and
                report['timeout_check']['no_adapter_local_fallback'], 'LAN simulation incomplete')
        earlier = json.loads((BASE/'evidence/terminal.json').read_text())
        info['offline'] = {'image':{'sha256':earlier['image_sha256']},'menu':earlier['target']['custom_menu']}
        require(collect.digest(trial_menu(files,'terminal')) == info['offline']['menu']['sha256'],
                'previous menu changed')
    return info, image, menu


def remote_program(profile):
    # Keep the remote command below the Windows SSH command length limit.
    source = (BASE / 'trial/boot_files.py').read_text(encoding='utf8')
    if profile=='partition-ram':
        from scripts.partition_ram import program
        return program(source)
    if profile=='jammy-daily':
        from scripts.jammy_daily_host import program
        return program(source)
    if profile=='jammy-close':
        from scripts.jammy_close_host import program
        return program(remote_program('jammy-disk'))
    if profile=='jammy-disk':
        from scripts.jammy_disk_host import program
        return program(remote_program('jammy-retry'))
    if profile=='jammy-retry':
        from scripts.jammy_retry_host import program
        return program(remote_program('jammy-lease'))
    if profile=='jammy-lease':
        from scripts.jammy_lease_host import program
        return program(remote_program('jammy-ready'))
    if profile=='jammy-ready':
        from scripts.jammy_ready_host import program
        return program(remote_program('jammy-fix'))
    if profile=='jammy-fix':
        from scripts.jammy_fix_host import program
        return program(remote_program('jammy-response'))
    if profile=='jammy-response':
        from scripts.jammy_response_host import program
        return program(remote_program('jammy-ram'))
    if profile=='jammy-ram':
        from scripts.jammy_ram_host import program
        return program(remote_program('jammy-watch'))
    if profile=='jammy-watch':
        from scripts.jammy_host import program
        return program(remote_program('station'))
    if profile=='noble-watch':
        from scripts.l420_watch_host import program
        return program(remote_program('noble'))
    if profile=='noble':
        from scripts.l420_host import program
        return program(remote_program('station'))
    if profile=='reserve':
        from scripts.reserve_host import program
        return program(remote_program('station'))
    if profile=='station':
        return (source[:source.index('def wired(')] +
                (BASE/'trial/station_menu.py').read_text(encoding='utf8')+'\n' +
                source[source.index('if __name__ =='):])
    if profile in ('gnome-tools','gnome-debug'):
        return (source[:source.index('def wired(')] +
                (BASE/'trial/gnome_tools_menu.py').read_text(encoding='utf8')+'\n' +
                source[source.index('if __name__ =='):])
    if profile=='gnome':
        import ast
        helpers=source[:source.index('def wired(')].replace('len(new) < 8192','len(new) < 12288')
        code = helpers + (BASE/'trial/gnome_menu.py').read_text(encoding='utf8')+'\n'+source[source.index('if __name__ =='):]
        compact = re.sub(r'^ +', lambda m: ' '*(len(m[0])//4), code, flags=re.M)
        require(ast.dump(ast.parse(code)) == ast.dump(ast.parse(compact)), 'remote program changed')
        return compact
    if profile=='desktop':
        # Sixth entry exceeds 8 KiB. Only this operation accepts the larger menu.
        helpers=source[:source.index('def wired(')].replace('len(new) < 8192','len(new) < 12288')
        return (helpers + (BASE/'trial/desktop_menu.py').read_text(encoding='utf8')+'\n' +
                source[source.index('if __name__ =='):])
    if profile in ('panel','kms'):
        return (source[:source.index('def wired(')] +
                (BASE/'trial/panel_menu.py').read_text(encoding='utf8')+'\n' +
                source[source.index('if __name__ =='):])
    if profile in ('system2','guard','managed','compare','warm','link','linked'):
        code=remote_program('network2')
        code=code.replace('10000000 < size < 220000000','1024 < size < 262144')
        code=code.replace('NETWORK = Path("/boot/kirin-ubuntu-net.gz")','NETWORK = Path("/boot/kirin-system.gz")')
        return code.replace('        checked_stock(spec)\n','''        checked_stock(spec)
        require(digest(Path("/boot/kirin-home.gz"))==spec["home_image"]["sha256"] and
                digest(Path("/boot/kirin-ubuntu-net.gz"))==spec["network_image"]["sha256"],"recovery")
''')
    if profile=='system':
        return remote_program('home').replace('/kirin-home.gz','/kirin-system.gz').replace(
            '        checked_stock(spec)\n',
            '        checked_stock(spec)\n        require(digest(Path("/boot/kirin-home.gz"))==spec["home_image"]["sha256"],"workspace")\n')
    if profile=='home':
        return (source[:source.index('def wired(')] +
                (BASE/'trial/home_menu.py').read_text(encoding='utf8')+'\n' +
                source[source.index('if __name__ =='):])
    if profile=='network2':
        start=source[:source.index('def swap_menu(')]
        selected=source[source.index('def refresh('):source.index('def apply(')]
        return start+selected+'apply = refresh\n'+source[source.index('if __name__ =='): ]
    return source[:source.index('def refresh(')]+source[source.index('def apply('):].replace(
        '    if "previous_net" in spec:\n        return refresh(mode, spec, stream)\n','')


def operate(target, secret, mode, folder, profile='systemd'):
    require(mode in ('install','verify','remove') or
            (profile=='jammy-daily' and mode in ('compact','fallback')), "operation")
    require(profile not in ('system','system2') or mode=='verify','unsafe System shutdown')
    require(profile!='guard' or mode!='remove','do not restore unsafe System')
    require(profile!='managed' or mode=='verify','RAM rehearsal failed: writable mode blocked')
    require(profile!='warm' or mode!='install','wireless shutdown stalled: writable mode blocked')
    require(profile!='link' or mode!='remove','do not restore unsafe warm')
    if profile=='jammy-daily' and mode in ('compact','fallback'):
        # These modes can only select the previously verified entries.
        from scripts.jammy_daily_host import candidate
        info, image, menu, _ = candidate(folder)
    else:
        info, image, menu = prepare_trial(folder, profile)
    program = remote_program(profile)
    remote = boot.SUDO + '-- /usr/bin/python3 -I -S -B -c ' + shlex.quote(program) + ' ' + mode
    payload = secret.encode() + b'\nKIRIN-TRIAL-FRAME\n' + json.dumps(info).encode() + b'\n'
    if profile in ('system2','guard','managed','compare','warm','link','linked'):
        if mode=='install':
            payload+=image
        if mode=='remove' and profile in ('managed','compare','warm','linked'):
            from trial.system_build import CACHE
            payload+=(CACHE/({'linked':'link.gz','warm':'compare.gz'}.get(profile,'guard.gz'))).read_bytes()
    elif profile=='network2':
        from trial.network_build import OUT, CANDIDATE
        if mode=='install':
            payload += image
            (CANDIDATE/'installed.json').write_text(json.dumps(info['image']),encoding='ascii')
        elif mode=='remove':
            payload += OUT.read_bytes()
    elif mode == 'install':
        payload += image + menu
    elif profile=='gnome' and mode=='remove':
        from scripts.gnome_host import restore
        payload += restore(info)
    env = dict(os.environ, SSH_ASKPASS=(BASE / 'scripts/askpass.sh').as_posix(),
               SSH_ASKPASS_REQUIRE='force', DISPLAY='local:0', KIRIN_ONESHOT=secret)
    args = [collect.program("ssh", True), *collect.OPTIONS, "-o", "PreferredAuthentications=password",
            "-o", "ForwardX11=no", "-o", "ControlPath=none", "-T", target, remote]
    result = subprocess.run(args, env=env, input=payload, capture_output=True, timeout=300)
    status = re.findall(rb'^KIRIN-TRIAL-(?:OK|FAIL) [a-zA-Z0-9 -]{1,50}$', result.stdout, re.M)
    if not status:
        print("Status missing. Streams:",len(result.stdout),len(result.stderr),
              [m.decode() for m in re.findall(rb'(?i)(?:syntaxerror|error|permission denied|not allowed|too long|incorrect password|argument list|authentication failure|killed|enoent|unknown option|invalid|python3|sudo|unexpected|traceback|failed|cannot|line [0-9]+|denied|timeout|broken pipe)', result.stderr+result.stdout)[:14]])
    require(len(status) == 1, f'incomplete status, exit {result.returncode}')
    print(status[0].decode())
    require(not result.returncode and status[0].decode() == 'KIRIN-TRIAL-OK ' + mode, 'operation failed')
    record = {'utc':collect.timestamp(), 'mode':mode, 'stock_verified':True, 'profile':profile,
              'image':info['image'], 'menu':info['menu']}
    if profile=='jammy-daily' and mode in ('compact','fallback','remove'):
        record.pop('image')
        record['menu'] = dict(size=len(info['fallback'].encode()),sha256=info['fallback_sha'])
        record['retired'] = sorted(info['retired'])
    if profile=='panel' and mode=='remove':
        record.update(image=info['linked_image'], menu=info['linked_menu'])
    if profile=='kms' and mode=='remove':
        record.update(image=info['panel_image'], menu=info['panel_menu'])
    if profile=='desktop' and mode=='remove':
        record.update(image=info['kms_image'], menu=info['kms_menu'])
    if profile=='gnome' and mode=='remove':
        record.update(image=info['desktop_image'], menu=info['desktop_menu'])
    if profile=='gnome-tools' and mode=='remove':
        record.update(image=info['gnome_image'], menu=info['gnome_menu'])
    if profile=='gnome-debug' and mode=='remove':
        record.update(image=info['tools_image'], menu=info['tools_menu'])
    if profile in ('network2','managed','compare','warm','linked') and mode=='remove':
        record['image']=info['previous_net']
    (folder / (mode + '-' + record['utc'] + '.json')).write_text(json.dumps(record,indent=2)+'\n',
                                                                 encoding='utf8',newline='\n')


MARKERS = {'systemd':'restart-requested.txt','terminal':'terminal-requested.txt','wired':'wired-requested.txt','network':'network-requested.txt'}
MARKERS['network2']='network2-requested.txt'
MARKERS['home']='home-requested.txt'
MARKERS['system']='system-requested.txt'
MARKERS['system2']='system2-requested.txt'
MARKERS['guard']='guard-requested.txt'
MARKERS['managed']='managed-requested.txt'
MARKERS['compare']='compare-requested.txt'
MARKERS['warm']='warm-requested.txt'
MARKERS['link']='link-requested.txt'
MARKERS['linked']='linked-requested.txt'
MARKERS['panel']='panel-requested.txt'
MARKERS['kms']='kms-requested.txt'
MARKERS['desktop']='desktop-requested.txt'


def restart_once(run, folder, profile='systemd'):
    require(profile not in ('system','system2','managed','warm'),'unsafe System shutdown')
    # No forcing, no persistent default change, never retry an ambiguous disconnect.
    readiness = run("""export LC_ALL=C
test -x /bin/systemctl || exit 1
test -z "$(cat /sys/power/resume_offset 2>/dev/null | grep -v '^0$')" || exit 1
if grep -qsx 1 /sys/class/power_supply/*/online; then echo KIRIN-AC
else
  for p in /sys/class/power_supply/*; do
    test "$(cat "$p/type" 2>/dev/null)" = Battery || continue
    if test "$(cat "$p/capacity")" -ge 60; then echo KIRIN-BATTERY; fi
  done
fi
case "$(/bin/systemctl is-system-running)" in running|degraded) ;; *) exit 1 ;; esac
test ! -e /run/systemd/shutdown/scheduled || exit 1
echo KIRIN-SYSTEM-READY
""")
    flags = readiness.splitlines()
    require(b'KIRIN-SYSTEM-READY' in flags and (b'KIRIN-AC' in flags or (
            profile in ('wired','network','network2') and b'KIRIN-BATTERY' in flags)), 'check power and shutdown status')
    marker = MARKERS[profile]
    with (folder / marker).open('x', encoding='ascii') as out:
        out.write(collect.timestamp() + '\n')
    print('Requesting one normal reboot. Do not retry on disconnect.', flush=True)
    run(boot.SUDO + '-- /bin/systemctl reboot')
    print('Reboot request accepted.', flush=True)


def verify_return(run, folder):
    """Confirm the live OS and the factory root independently of a responding TCP port."""
    facts = run("""export LC_ALL=C
grep -Eiq '^ID="?uos"?$' /etc/os-release || exit 1
test "$(findmnt -nro SOURCE /)" = /dev/sdd3 || exit 1
test "$(cat /sys/class/net/wlan0/operstate)" = up || exit 1
if grep -qw kirin_ram_trial /proc/cmdline; then exit 1; fi
awk '{print "KIRIN-UOS-OK",int($1)}' /proc/uptime
""")
    results = re.findall(rb'^KIRIN-UOS-OK ([0-9]+)$', facts, re.M)
    require(len(results) == 1, 'could not verify live OS')
    state = {'utc':collect.timestamp(), 'system':'UOS', 'roota': True,
             'wlan0_up': True, 'uptime_seconds':int(results[0])}
    print(state, flush=True)
    (folder / ('returned-' + state['utc'] + '.json')).write_text(json.dumps(state, indent=2)+'\n',
                                                                    encoding='utf8', newline='\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target")
    parser.add_argument("--password", action="store_true", required=True)
    parser.add_argument("--profile", choices=list(MARKERS), default='systemd')
    ops = parser.add_mutually_exclusive_group(required=True)
    ops.add_argument("--backup", action="store_true")
    for kind in ("install", "verify", "remove", "restart-once", "check-return"):
        ops.add_argument("--" + kind, metavar="STOCK_BACKUP_FOLDER")
    args = parser.parse_args()
    require(sys.stdin.isatty() and re.fullmatch(r"[a-zA-Z0-9_][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*",args.target),
            "need known user@host and terminal")
    secret = getpass.getpass("SSH password: ")
    run = boot.command_runner(args.target, secret)
    if args.backup:
        preflight(run)
    else:
        mode = next(m for m in ('install','verify','remove','restart_once','check_return') if getattr(args,m))
        require(boot.inventory(run, list_files=False)['all_rule_observed'], "access")
        folder = LOGS / getattr(args,mode)
        if mode == 'check_return':
            marker = MARKERS[args.profile]
            require((folder / marker).is_file(), 'no trial request')
            verify_return(run, folder)
        if args.profile=='home' and mode in ('install','restart_once'):
            from scripts.home_host import enroll
            enroll(run,'verify')
        if args.profile in ('system','system2','guard','managed','compare','warm','link','linked') and mode in ('install','restart_once'):
            from scripts.system_host import enroll
            enroll(run,'verify')
        operate(args.target, secret, 'verify' if mode in ('restart_once', 'check_return') else mode, folder,
                args.profile)
        if mode == 'restart_once':
            restart_once(run, folder, args.profile)


if __name__ == '__main__':
    main()
