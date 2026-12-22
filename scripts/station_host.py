"""Windows controller. New menu item only, no remote reboot or host disk attachment."""
import argparse
from functools import lru_cache
import getpass
import json
from pathlib import Path
import re
import sys

from lab import station_check
from lab.build import check
from scripts import gnome_host, system_host, trial_host as host
from scripts.collect import digest
from trial import workstation_build as w, station_desktop as desktop

describe=gnome_host.describe


def menu(old):
    recovery=desktop.debug.g.RECOVERY
    source=(recovery/'custom.cfg').read_bytes()
    block,=[b for b in source.split(b'menuentry ') if b' kirin_system ' in b]
    new=b'menuentry '+block
    for before,after in [(b'Ubuntu 24.04 System',b'Ubuntu 24.04 GNOME Desktop'),
                         (b"'kirin-system'",b"'kirin-station'"),
                         (w.system.FLAGS.encode(),w.FLAGS.encode()),
                         (b'/kirin-system.gz',b'/kirin-station.gz')]:
        check(new.count(before)==1,'System template')
        new=new.replace(before,after)
    data=old+new
    check(old.endswith(b'\n') and data.count(b'menuentry ')==3 and len(data)<8192 and
          not any(n in new for n in (b'resume=',b'kirin_qemu',b'/kirin-system.gz',b'kirin_gnome')),
          'station menu')
    return data


def candidate(folder):
    info,_,old=gnome_host.prepare_debug(folder)
    baseline=json.loads((host.BASE/'evidence/gnome.json').read_text())['debug']['operations'][-1]
    check(baseline['stock_verified'] and baseline['mode']=='verify' and
          all(info[k]==baseline[k] for k in ('image','menu')), 'debug baseline')
    base=w.system.home.base()
    cfg=json.loads(system_host.MANIFEST.read_text())['device']
    check(w.system.addon(cfg,base,managed=True,linked=True)==
          (desktop.debug.g.RECOVERY/'kirin-system.gz').read_bytes(), 'linked enrollment')
    packages=w.package_layer()
    support=desktop.support()
    image=packages+w.addon(cfg,base,support)
    check(100000000<len(image)<250000000,'station size')
    keys={'ubuntu-net':'network_image','panel':'panel_image','panel-kms':'kms_image',
          'desktop':'desktop_image','gnome':'gnome_image','gnome-tools':'tools_image','gnome-debug':'image'}
    data=menu(old)
    spec=dict(stock=info['stock'],keep={'kirin-'+k+'.gz':info[v]['sha256'] for k,v in keys.items()},
              before=describe(old),menu=describe(data),image=describe(image))
    check(len(json.dumps(spec))<8190,'descriptor')
    sim=station_check.spec()
    proof=dict(packages=digest(packages),disk='synthetic',network=False,
               field_template=digest(w.addon(sim,base,support)))
    for case in ('write','read'):
        proof[case]=digest(w.addon(sim,base,station_check.desktop(case)))
    return spec,image,data,proof


@lru_cache(maxsize=1)
def prepare(folder):
    spec,image,data,proof=candidate(folder)
    check(proof==json.loads((w.stage.CACHE/'proof.json').read_text()),'simulation required')
    return spec,image,data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('action',choices=['install','verify','remove'])
    opts=parser.parse_args()
    folder,=[d.parent for d in host.LOGS.glob('*-stock/boot.dpapi')]
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',opts.target),'target')
    from scripts import station_host as canonical
    canonical.prepare(folder)
    password=getpass.getpass('UOS SSH (hidden): ')
    run=host.boot.command_runner(opts.target,password)
    check(host.boot.inventory(run,list_files=False)['all_rule_observed'],'access')
    out=run("""set -e
grep -Eiq '^ID="?uos"?$' /etc/os-release
test "$(findmnt -nro SOURCE /)" = /dev/sdd3
test "$(findmnt -nro SOURCE /data)" = /dev/sdd5
test "$(cat /sys/class/graphics/fb0/name)" = hisidrmfb
test "$(cat /sys/class/drm/card0-eDP-1/status)" = connected
test "$(head -1 /sys/class/drm/card0-eDP-1/modes)" = 2160x1440
echo KIRIN-UOS-STATION""")
    check(out.strip()==b'KIRIN-UOS-STATION','target machine')
    if opts.action=='install':
        host.operate(opts.target,password,'verify',folder,'gnome-debug')
    host.operate(opts.target,password,opts.action,folder,'station')
    if opts.action!='verify':
        host.operate(opts.target,password,'verify',folder,'station' if opts.action=='install' else 'gnome-debug')
    print('Verified. No reboot requested.')


if __name__=='__main__':
    main()
