"""Verify or enroll the L420D home image. No partition changes, no file reuse."""
import argparse
import getpass
import json
import re
import shlex
import sys
import uuid
from scripts import collect, inspect_boot, trial_host
from trial import home_build as home

MANIFEST=home.CACHE/'device.json'
ADDON=home.CACHE/'home.gz'


def proof():
    from lab.home_check import SPEC
    report=json.loads((home.CACHE/'tested.json').read_text())
    trial_host.require(report['lab_addon']==collect.digest(home.addon(SPEC)) and
                       report['base']==collect.digest(home.base()) and report['persisted'] and
                       report['outside_data_unchanged'] and set(report['refused'])=={'wrong','dirty','suspend'},
                       'test this version before enrollment')


def prepare(folder):
    spec,_,menu=trial_host.prepare_trial(folder,'network2')
    data=json.loads(MANIFEST.read_text())
    image=ADDON.read_bytes()
    trial_host.require(collect.digest(image)==data['addon'] and data['base']==spec['image']['sha256'],
                       'unknown home extension')
    entry=menu[menu.rindex(b'menuentry '):]
    entry=entry.replace(b'Ubuntu 24.04 Network',b'Ubuntu 24.04 Workspace').replace(
        b"'kirin-lan'",b"'kirin-home'").replace(home.net.FLAGS.encode(),home.FLAGS.encode()).replace(
        b'initrd /kirin-ubuntu-net.gz',b'initrd /kirin-ubuntu-net.gz /kirin-home.gz')
    trial_host.require(entry.count(b'kirin_home rdinit=/home-init')==1 and
                       entry.count(b' /kirin-home.gz')==1 and b'kirin-home' in entry and
                       b'Workspace' in entry and len(entry)+len(menu)<8192,'workspace menu')
    spec['network_menu']=spec['menu']
    spec['network_image']=spec['image']
    spec['image']={'size':len(image),'sha256':data['addon']}
    menu+=entry
    spec['menu']={'size':len(menu),'sha256':collect.digest(menu)}
    return spec,image,menu


def enroll(run,mode):
    if mode=='inspect':
        summary=run(inspect_boot.SUDO+r"""-- /bin/sh -c '
for p in /data /data/root /data/var /data/opt; do
  stat -c "DIR %n %u %g %a" "$p"
done
getconf PAGE_SIZE | sed "s/^/PAGE /"
for f in /sys/class/power_supply/*/online; do echo "ONLINE $(cat "$f")"; done
awk -F: "\$4==0 {n++} END {print \"GROUPZERO\",n}" /etc/passwd
getent group 0 | awk -F: "{print \"EXTRA\",length(\$4)}"
df -B1 --output=avail /data | tail -1 | sed "s/^/FREE /"
'""")
        for line in summary.splitlines():
            if re.fullmatch(rb'(DIR /data[/a-z]*|PAGE|ONLINE|GROUPZERO|EXTRA|FREE) [0-9 ]+',line):
                print(line.decode())
    program=(home.HERE/'provision_home.py').read_text(encoding='utf8')
    prefix=inspect_boot.SUDO+'-- /usr/bin/python3 -I -S -B -c '+shlex.quote(program)+' '
    def execute(args):
        raw=run(prefix+args)
        problem=re.search(rb'^KIRIN-HOME-ERROR [A-Za-z]+ [0-9,]+ [0-9-]+ [0-9-]+$',raw,re.M)
        if problem:
            raise SystemExit(problem[0].decode())
        return raw
    raw=execute('inspect')
    for line in raw.splitlines():
        if re.fullmatch(rb'KIRIN-FILE [0-9 ]+',line):
            print(line.decode())
    rows=re.findall(rb'^KIRIN-INSPECT (\{.+\})$',raw,re.M)
    trial_host.require(len(rows)==1,'inspection failed')
    current=json.loads(rows[0])
    available=current.pop('available')
    trial_host.require(current['parts']==home.PARTS and current['disk']=='sdd'
                       and current['size']==home.SIZE,'disk layout differs')
    print('L420D Data and swap recognized, layout matches, new directory available:',available)
    if mode=='inspect':
        return
    if mode=='create':
        proof()
        trial_host.require(available and not MANIFEST.exists() and not ADDON.exists(),'already enrolled')
        spec=dict(current,home=str(uuid.uuid4()))
        image=home.addon(spec)
        with ADDON.open('xb') as out:
            out.write(image)
        with MANIFEST.open('x',encoding='ascii') as out:
            json.dump(dict(device=spec,addon=collect.digest(image),base=collect.digest(home.base())),out)
    else:
        spec=json.loads(MANIFEST.read_text())['device']
        trial_host.require(not available and current=={k:v for k,v in spec.items() if k!='home'},'wrong disk')
    result=execute(mode+' '+shlex.quote(json.dumps(spec)))
    trial_host.require(b'KIRIN-HOME-VERIFIED' in result,'image verification failed')
    print('Home image checked. No partition changes.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('--password',action='store_true',required=True)
    parser.add_argument('--mode',choices=['inspect','create','verify','reserve'],required=True)
    args=parser.parse_args()
    if not sys.stdin.isatty() or not re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',args.target):
        parser.error('trusted user@host and interactive password required')
    run=inspect_boot.command_runner(args.target,getpass.getpass('SSH password: '))
    enroll(run,args.mode)


if __name__=='__main__':
    main()
