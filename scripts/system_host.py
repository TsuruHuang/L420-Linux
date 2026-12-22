"""UOS controller for the additional System profile. No reuse of existing files."""
import argparse
import getpass
import json
import re
import shlex
import sys
import uuid
from scripts import collect, home_host, inspect_boot, trial_host
from trial import system_build as system
from lab.build import check

MANIFEST=system.CACHE/'device.json'
ADDON=system.CACHE/'system.gz'


def proof(candidate=False,managed=False,warm=False,linked=False):
    from lab.system_check import spec
    name='managed-tested.json' if managed else ('candidate-tested.json' if candidate else 'tested.json')
    if warm:
        name='warm-tested.json'
    if linked:
        name='linked-tested.json'
    report=json.loads((system.CACHE/name).read_text())
    base=system.home.base()
    check(report['addon']==collect.digest(system.addon(spec(),base,managed=managed,warm=warm,linked=linked)) and
          report['base']==collect.digest(base) and report['refused']==['suspend','dirty','wrong'] and
          report['install']=='aws' and report['recover']=='generic' and
          all(report[k] for k in ('native_ext4','home','stable_key','less','closed','outside_data_unchanged')),
          'test this exact version before enrollment')
    return base


def prepare_update(folder):
    info,previous,menu=prepare(folder)
    frozen=system.CACHE/'system2.gz'
    data=json.loads(MANIFEST.read_text())
    if not frozen.exists():
        payload=system.addon(data['device'],proof(candidate=True))
        with frozen.open('xb') as f:
            f.write(payload)
    payload=frozen.read_bytes()
    check(payload==system.addon(data['device'],proof(candidate=True)) and payload!=previous,
          'unverified shutdown fix')
    info['previous_net']=info['image']
    info['image']={'size':len(payload),'sha256':collect.digest(payload)}
    return info,payload,menu


def prepare_guard(folder):
    from lab.system_check import spec
    info,previous,menu=prepare_update(folder)
    check(collect.digest(previous)=='d3365031d7c6adb99ad44c63f24498fa31bb57c4d3b6fe7e22d9e006c834ef3f',
          'not the enrolled second version')
    base=system.home.base()
    report=json.loads((system.CACHE/'guard-tested.json').read_text())
    check(report==dict(base=collect.digest(base),addon=collect.digest(system.addon(spec(),base,rehearsal=True)),
                       kernels=['aws','generic'],unchanged=True,loaded_package=True,closed=True),
          'run lab.guard_check first')
    payload=system.addon(json.loads(MANIFEST.read_text())['device'],base,rehearsal=True)
    check(payload!=previous and 1024<len(payload)<262144,'guard image')
    info['previous_net']=info['image']
    info['image']={'size':len(payload),'sha256':collect.digest(payload)}
    return info,payload,menu


def prepare_compare(folder):
    from lab.system_check import spec
    info,previous,menu=prepare_guard(folder)
    check(previous==(system.CACHE/'guard.gz').read_bytes(),'guard cache')
    base=system.home.base()
    report=json.loads((system.CACHE/'compare-tested.json').read_text())
    check(report==dict(base=collect.digest(base),addon=collect.digest(system.addon(spec(),base,compare=True)),
                       kernels=['aws','generic'],unchanged=True,loaded_package=True,closed=True),
          'run both comparisons first')
    payload=system.addon(json.loads(MANIFEST.read_text())['device'],base,compare=True)
    check(payload!=previous and 1024<len(payload)<262144,'comparison image')
    info['previous_net']=info['image']
    info['image']={'size':len(payload),'sha256':collect.digest(payload)}
    return info,payload,menu


def prepare_managed(folder,warm=False):
    from lab.system_check import spec
    info,guard,menu=prepare_compare(folder) if warm else prepare_guard(folder)
    cache='compare.gz' if warm else 'guard.gz'
    check(guard==(system.CACHE/cache).read_bytes(),'rehearsal cache')
    if warm:
        check(system.home.net.records('system.json')['compare']['hardware']['result']=='A PASS / Radio UP / B PASS',
              'physical comparison required')
    base=proof(managed=True,warm=warm)
    busy=json.loads((system.CACHE/('warm-busy.json' if warm else 'managed-busy.json')).read_text())
    check(busy==dict(addon=collect.digest(system.addon(spec(),base,managed=True,warm=warm)),private_root_closed=True),
          'test session cleanup first')
    payload=system.addon(json.loads(MANIFEST.read_text())['device'],base,managed=True,warm=warm)
    check(payload!=guard and 1024<len(payload)<262144,'managed image')
    info['previous_net']=info['image']
    info['image']={'size':len(payload),'sha256':collect.digest(payload)}
    return info,payload,menu


def prepare_link(folder):
    from lab.system_check import spec
    info,previous,menu=prepare_managed(folder,warm=True)
    check(previous==(system.CACHE/'warm.gz').read_bytes(),'warm cache')
    base=system.home.base()
    report=json.loads((system.CACHE/'link-tested.json').read_text())
    lab=system.addon(spec(),base,rehearsal=True,link=True)
    check(report==dict(base=collect.digest(base),addon=collect.digest(lab),
                       kernels=['aws','generic'],unchanged=True,loaded_package=True,closed=True),
          'run isolated link rehearsal first')
    payload=system.addon(json.loads(MANIFEST.read_text())['device'],base,rehearsal=True,link=True)
    check(payload!=previous and 1024<len(payload)<262144,'isolated link image')
    info['previous_net']=info['image']
    info['image']={'size':len(payload),'sha256':collect.digest(payload)}
    return info,payload,menu


def prepare_linked(folder):
    from lab.system_check import spec
    info,previous,menu=prepare_link(folder)
    check(previous==(system.CACHE/'link.gz').read_bytes(),'link cache')
    observed=system.home.net.records('system.json')['link']['hardware']
    check(all(observed.get(k) is True for k in ('wifi_connected','exit_pass','volumes_clean')),
          'physical radio exit rehearsal missing')
    base=proof(managed=True,linked=True)
    busy=json.loads((system.CACHE/'linked-busy.json').read_text())
    lab=system.addon(spec(),base,managed=True,linked=True)
    check(busy==dict(addon=collect.digest(lab),private_root_closed=True),'test session cleanup first')
    payload=system.addon(json.loads(MANIFEST.read_text())['device'],base,managed=True,linked=True)
    check(payload!=previous and 1024<len(payload)<262144,'persistent link image')
    info['previous_net']=info['image']
    info['image']={'size':len(payload),'sha256':collect.digest(payload)}
    return info,payload,menu


def prepare(folder):
    data=json.loads(MANIFEST.read_text())
    spec,_,menu=home_host.prepare(folder)
    image=ADDON.read_bytes()
    check(data['addon']==collect.digest(image) and data['base']==spec['network_image']['sha256']
          and spec['menu']==system.home.net.records('home.json')['hardware']['operations'][0]['menu'],
          'workspace changed')
    entry=menu[menu.rindex(b'menuentry '):]
    entry=entry.replace(b'Ubuntu 24.04 Workspace',b'Ubuntu 24.04 System').replace(
         b"'kirin-home'",b"'kirin-system'").replace(system.home.FLAGS.encode(),system.FLAGS.encode()).replace(
         b' /kirin-home.gz',b' /kirin-system.gz')
    check(entry.count(b'kirin_system rdinit=/system-init')==1 and b'Ubuntu 24.04 System' in entry
          and b"'kirin-system'" in entry and entry.count(b' /kirin-system.gz')==1 and len(menu+entry)<8192,
          'system menu')
    spec['home_image']=spec['image']
    spec['network_menu']=spec['menu']
    spec['image']={'size':len(image),'sha256':data['addon']}
    menu+=entry
    spec['menu']={'size':len(menu),'sha256':collect.digest(menu)}
    return spec,image,menu


def program():
    source=(system.HERE/'provision_home.py').read_text(encoding='utf8')
    return (source[:source.index('def create(')]+source[source.index('def verify('):source.index('def main(')]
            +(system.HERE/'provision_system.py').read_text(encoding='utf8'))


def enroll(run,mode):
    check(mode in ('create','verify'),'mode')
    current=json.loads(home_host.MANIFEST.read_text())['device']
    if mode=='create':
        base=proof()
        check(not MANIFEST.exists() and not ADDON.exists(),'already enrolled')
        spec=dict(current,system=str(uuid.uuid4()),system_size=system.SIZE)
        image=system.addon(spec,base)
        with ADDON.open('xb') as out:
            out.write(image)
        with MANIFEST.open('x',encoding='ascii') as out:
            json.dump(dict(device=spec,addon=collect.digest(image),base=collect.digest(base)),out)
    else:
        spec=json.loads(MANIFEST.read_text())['device']
        check(spec==dict(current,system=spec['system'],system_size=system.SIZE),'device')
    command=inspect_boot.SUDO+'-- /usr/bin/python3 -I -S -B -c '+shlex.quote(program())+' '+mode+' '+shlex.quote(json.dumps(spec))
    check(len(command)<7800,'command length')
    raw=run(command)
    for line in raw.splitlines():
        if re.fullmatch(rb'KIRIN-SYSTEM-(ERROR [A-Za-z]+ [-0-9 ]+|VERIFIED [0-9 ]+)',line):
            print(line.decode())
    check(b'KIRIN-SYSTEM-VERIFIED' in raw,'verification failed')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('--password',action='store_true',required=True)
    parser.add_argument('--mode',choices=('verify','create'),required=True)
    args=parser.parse_args()
    check(sys.stdin.isatty() and re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',args.target),'trusted user@host')
    secret=getpass.getpass('SSH password: ')
    run=inspect_boot.command_runner(args.target,secret)
    check(inspect_boot.inventory(run,list_files=False)['all_rule_observed'],'permission')
    enroll(run,args.mode)
