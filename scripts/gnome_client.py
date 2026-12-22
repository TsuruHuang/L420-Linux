"""Per-boot GNOME RAM SSH and SFTP. Never overwrite the persistent System host pin."""
import argparse
import ipaddress
import json
import re
import subprocess as sp
import sys
import tempfile
from pathlib import Path

from scripts import network_client as client
from scripts.collect import digest


def validate(data):
    if (not isinstance(data, dict) or set(data) != {'cpu_pct','glx','mode','cores','shell_libs'} or
            data['glx'] not in ('llvmpipe','mali','softpipe','unknown','unavailable') or
            not isinstance(data['shell_libs'],list) or
            not set(data['shell_libs']) <= {'libLLVM','libgallium','libmutter','libmali'} or
            not isinstance(data['mode'],list) or len(data['mode']) != 2 or
            data['mode'][0] != '2160x1440' or not re.fullmatch(r'\d{1,3}\.\d{1,3}',data['mode'][1]) or
            type(data['cores']) != int or not 1 <= data['cores'] <= 16 or
            not isinstance(data['cpu_pct'],list) or len(data['cpu_pct']) != 6 or
            not all(isinstance(row,dict) and 'gnome-shell' in row and set(row) <= {'gnome-shell','Xorg'}
                    and all(type(v) in (int,float) and 0 <= v <= 2000 for v in row.values())
                    for row in data['cpu_pct'])):
        raise ValueError('invalid report')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['identify','sample','exec','put','get','shell','stage-desktop',
                                         'check-offline-data','backup-offline','stage-partition','partition-plan',
                                         'install-partition','apps-plan','apps-install','apps-remove-demo',
                                         'wifi-install','wifi-restore','offline-check','offline-plan','offline-install',
                                         'kirin-plan','kirin-upgrade',
                                         'firefox-media','check-independent','backup-independent','check-current','backup-current','gpu-independent',
                                         'shared-check','shared-install','migration-check','migration-backup',
                                         'return-check','return-join',
                                         'migration-preview','migration-apply','home-check','home-install',
                                         'daily-retire-check','daily-retire-apply','daily-retire-audit',
                                         'noble-preserve','noble-inspect',
                                         'noble-rehearse','noble-retire','noble-audit','noble-clean-backup',
                                         'compact-check','compact-stage','compact-activate','compact-audit','compact-release'])
    parser.add_argument('--backup', help='verified Independent backup folder name for shared modes')
    parser.add_argument('--packages', nargs='+', help='Independent offline app names')
    parser.add_argument('--command', help='reviewed Ubuntu command for exec')
    parser.add_argument('--pipe-input', action='store_true', help='pass up to 1024 bytes to the reviewed command')
    parser.add_argument('--name', help='single filename in the private gnome-work directory')
    parser.add_argument('--address')
    parser.add_argument('--fingerprint')
    args = parser.parse_args()
    if args.mode.startswith('shared-') != bool(args.backup):
        parser.error('only shared modes require --backup')
    if args.mode.startswith(('offline-', 'kirin-')) != bool(args.packages):
        parser.error('offline app and Kirin package modes require --packages')
    addr = ipaddress.IPv4Address(args.address or (client.DIR/'last-ubuntu.txt').read_text().strip())
    if not any(addr in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        parser.error('private address only')
    if args.mode != 'identify' and not args.fingerprint:
        parser.error('confirm the full fingerprint shown by debug')
    if (args.mode == 'exec') != bool(args.command):
        parser.error('only exec needs --command')
    if args.pipe_input and args.mode != 'exec':
        parser.error('only exec accepts input')
    if args.mode in ('put','get') and not re.fullmatch(r'[A-Za-z0-9][\w.-]{0,96}', args.name or ''):
        parser.error('provide a filename without directories')
    line, offered = client.read_public_identity(addr)
    if args.mode == 'identify':
        print(offered)
        return
    if args.fingerprint != offered:
        raise SystemExit('GNOME session identity changed')
    with tempfile.TemporaryDirectory(prefix='gnome-client-',dir=client.DIR) as folder:
        tmp = Path(folder)
        raw, pub = client.identity()
        if digest(pub) != json.loads((client.DIR/'built.json').read_text())['client_public_sha256']:
            raise SystemExit('client identity changed')
        client.write_private_key(tmp/'key',raw)
        (tmp/'known').write_bytes(line+b'\n')
        options = ['BatchMode=yes','IdentitiesOnly=yes','IdentityAgent=none','PasswordAuthentication=no',
                   'KbdInteractiveAuthentication=no','ForwardAgent=no','ClearAllForwardings=yes',
                   'UpdateHostKeys=no','HostKeyAlgorithms=ssh-ed25519','ConnectTimeout=7',
                   'UserKnownHostsFile=known','GlobalKnownHostsFile=none','StrictHostKeyChecking=yes']
        base = ['-F','none','-i','key',*['-o'+opt for opt in options]]
        target = 'ubuntu@'+str(addr)
        if args.mode in ('return-check','return-join'):
            from scripts.return_ram import send
            return send(['ssh',*base,'-oServerAliveInterval=15','-oServerAliveCountMax=5',
                         '-p','2222','-T',target],tmp,args.mode=='return-join')
        if args.mode in ('migration-preview','migration-apply'):
            from scripts.migration_control import send
            return send(['ssh',*base,'-oServerAliveInterval=15','-oServerAliveCountMax=5',
                         '-p','2222','-T',target],tmp,args.name,args.mode=='migration-apply')
        if args.mode in ('migration-check','migration-backup'):
            from scripts.migration_backup import capture
            return capture(['ssh',*base,'-oServerAliveInterval=15','-oServerAliveCountMax=5',
                            '-p','2222','-T',target],tmp,args.mode=='migration-backup')
        if args.mode.startswith('compact-'):
            from scripts.noble_compact import send
            return send(['ssh',*base,'-oServerAliveInterval=15','-oServerAliveCountMax=6',
                         '-p','2222','-T',target],tmp,args.mode.split('-')[1])
        if args.mode in ('noble-preserve','noble-clean-backup'):
            from scripts.noble_preserve import capture
            return capture(['ssh',*base,'-oServerAliveInterval=15','-oServerAliveCountMax=6',
                            '-p','2222','-T',target],tmp,clean=args.mode=='noble-clean-backup')
        if args.mode in ('noble-inspect','noble-rehearse','noble-retire','noble-audit'):
            from scripts.noble_retire import send
            return send(['ssh',*base,'-oServerAliveInterval=15','-oServerAliveCountMax=6',
                         '-p','2222','-T',target],tmp,args.mode.split('-')[1])
        if args.mode.startswith('daily-retire-'):
            from scripts.daily_retire import send
            return send(['ssh',*base,'-oServerAliveInterval=15','-p','2222','-T',target],
                        tmp,args.mode.removeprefix('daily-retire-'))
        if args.mode in ('home-check','home-install'):
            from scripts.independent_home import send
            return send(['ssh',*base,'-p','2222','-T',target],tmp,args.mode=='home-install')
        if args.mode.startswith('shared-'):
            from scripts.independent_shared import send
            return send(['ssh',*base,'-p','2222','-T',target],tmp,args.backup,args.mode=='shared-install')
        if args.mode == 'gpu-independent':
            from scripts.independent_gpu import run
            return run(['ssh',*base,'-p','2222','-T',target],tmp)
        if args.mode == 'firefox-media':
            from scripts.firefox_probe import run
            return run(['ssh',*base,'-p','2222','-T',target],tmp)
        if args.mode.startswith('kirin-'):
            from scripts.kirin_update import send
            return send(['ssh',*base,'-p','2222','-T',target],tmp,args.packages,args.mode,offered)
        if args.mode.startswith('offline-'):
            from scripts.offline_apps import send
            return send(['ssh',*base,'-p','2222','-T',target],tmp,args.packages,args.mode)
        if args.mode in ('wifi-install','wifi-restore'):
            from scripts.partition_wifi import send
            return send(['ssh',*base,'-p','2222','-T',target],tmp,args.mode=='wifi-restore')
        if args.mode.startswith('apps-'):
            from scripts.jammy_apps import send
            return send(['ssh',*base,'-p','2222','-T',target],tmp,args.mode[5:])
        if args.mode in ('partition-plan','install-partition'):
            from scripts.partition_install import control
            return control(['ssh', *base, '-p', '2222', '-T', target], tmp, args.name,
                           args.mode == 'install-partition')
        if args.mode == 'stage-partition':
            from scripts.partition_stage import stage
            return stage(['ssh', *base, '-p', '2222', '-T', target], tmp)
        if args.mode == 'backup-offline':
            from scripts.partition_backup import capture
            return capture(['ssh', *base, '-oServerAliveInterval=15', '-oServerAliveCountMax=5',
                            '-p', '2222', '-T', target], tmp)
        if args.mode in ('check-independent', 'backup-independent', 'check-current', 'backup-current'):
            from scripts.independent_backup import capture
            return capture(['ssh', *base, '-oServerAliveInterval=15', '-oServerAliveCountMax=5',
                            '-p', '2222', '-T', target], tmp, args.mode.startswith('backup-'),
                           current=args.mode.endswith('-current'))
        if args.mode == 'check-offline-data':
            from scripts.partition_ram import check_offline
            return check_offline(['ssh', *base, '-p', '2222', '-T', target], tmp)
        if args.mode == 'stage-desktop':
            from scripts.l420_media import stage
            return stage(['ssh', *base, '-p', '2222', '-T', target], tmp)
        if args.mode == 'shell':
            raise SystemExit(sp.run(['ssh',*base,'-p','2222','-t',target], cwd=tmp).returncode)
        if args.mode in ('put','get'):
            work = client.DIR/'gnome-work'
            work.mkdir(exist_ok=True)
            local = work/args.name
            if local.is_symlink() or local.resolve().parent != work.resolve():
                parser.error('invalid local file')
            if args.mode == 'put':
                (tmp/'upload').write_bytes(local.read_bytes())
                batch = 'put upload /home/ubuntu/'+args.name
            else:
                if local.exists():
                    parser.error('refuse to overwrite a local copy')
                batch = 'get /home/ubuntu/'+args.name+' download'
            sp.run(['sftp',*base,'-P','2222','-b','-',target],cwd=tmp,
                   input=(batch+'\n').encode(),timeout=180,check=True)
            if args.mode == 'get':
                with local.open('xb') as out:
                    out.write((tmp/'download').read_bytes())
            return
        command = args.command if args.mode == 'exec' else 'python3 -ISB /panel/desk_report.py'
        pipe = {}
        if args.pipe_input:
            data = sys.stdin.buffer.read(1025)
            if not 0 < len(data) <= 1024:
                parser.error('invalid input length')
            pipe['input'] = data
        result = sp.run(['ssh',*base,'-p','2222','-T',target,command],
                        cwd=tmp, capture_output=True, timeout=120, **pipe)
        if args.mode == 'exec':
            sys.stdout.buffer.write(result.stdout)
            sys.stderr.buffer.write(result.stderr)
            raise SystemExit(result.returncode)
        if result.returncode or len(result.stdout) > 2048:
            raise SystemExit('no report, confirm local state before reconnecting')
        print(json.dumps(validate(json.loads(result.stdout))))


if __name__ == '__main__':
    main()
