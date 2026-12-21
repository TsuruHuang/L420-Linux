"""Windows controller. Read-only inspection by default, explicit UOS stage and RAM install."""
import argparse
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import uuid
from scripts import collect, factory_prepare as prep, inspect_boot
from scripts import partition_backup as backup
from trial import factory_boot as boot

check=prep.check
ROOT=collect.ROOT/'references/jammy/factory22'


def private(value):
    address=ipaddress.IPv4Address(value)
    check(any(address in ipaddress.ip_network(net) for net in
              ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')),'private LAN only')
    return str(address)


def confirm(text,detail=''):
    if detail:
        print(detail)
    check(input('Type '+text+' to proceed: ').strip()==text,'cancelled')


def stock_reply(raw):
    # UOS sudo can append its own status after the program's single output line.
    rows=raw.splitlines()
    if rows and rows[-1]==b'Verification successful':
        rows.pop()
    check(len(rows)==1 and rows[0].strip(),'unexpected UOS response')
    return rows[0]


def stock_loader(program):
    # Bind the code length and digest before execution. sudo consumes its line separately.
    loader=("import sys,hashlib; s=sys.stdin.buffer.read("+str(len(program))+"); "
            "sys.exit(1) if hashlib.sha256(s).hexdigest()!='"+collect.digest(program)+"' else "
            "exec(compile(s,'factory-uos','exec'))")
    return inspect_boot.SUDO+'-- /usr/bin/python3 -ISBu -c '+shlex.quote(loader)


def save_stock(folder,stock,record,table):
    backup.seal(folder/'gpt.dpapi',table)
    for i,name in enumerate(inspect_boot.FILES):
        raw=stock[name]
        for pos in range(0,len(raw),backup.CHUNK):
            backup.seal(folder/f'boot-{i}-{pos}.dpapi',raw[pos:pos+backup.CHUNK])
    backup.seal(folder/'machine.dpapi',json.dumps(record,sort_keys=True).encode())
    check(check_stock(folder)==record,'stock readback')


def check_stock(folder):
    record=json.loads(backup.unseal(folder/'machine.dpapi'))
    check(collect.digest(backup.unseal(folder/'gpt.dpapi'))==record['info']['table'],'original GPT')
    for i,name in enumerate(inspect_boot.FILES):
        h=hashlib.sha256()
        for part in sorted(folder.glob(f'boot-{i}-*.dpapi'),key=lambda p:int(p.stem.split('-')[-1])):
            h.update(backup.unseal(part))
        check(h.hexdigest()==record['stock'][name],'boot backup')
    return record


def differences(state):
    parts=state['parts']
    changes=[]
    if not state['known_model']:
        changes.append('产品型号与实测样机不同，主板标识匹配')
    if parts!=prep.kit.reference() or state['size']!=prep.kit.SIZE:
        changes.append(f"硬盘 {state['size']/10**9:.1f} GB，分区容量或位置与样机不同")
    if changes:
        gib=parts[4][1]/2**21
        changes.append(f'Data 将从 {gib:.1f} GiB 缩至 {gib-48:.1f} GiB，其余已有分区位置和大小保持不变。该组合未经实机验证。')
    return '。'.join(changes)


def enroll(run,submit,action,image,media,supplement,root,key_dir,approve,*,internet=True,expected=None):
    check(action in ('inspect','stage','setup'),'unknown enrollment step')
    base,busy,rows=media
    source=prep.probe('factory_readiness.py')+b'\nprint(json.dumps(report()))'
    status=json.loads(run('/usr/bin/python3 -ISB -c '+shlex.quote(source.decode())))
    if status['status']!='sample_match_only':
        failed=[k for k,v in status['checks'].items() if v!='match']
        raise ValueError('seven-partition preflight: '+','.join(failed))
    ctrl=private(run('printf "%s" "$SSH_CONNECTION"').decode().split()[0])
    state=json.loads(submit(prep.enroll_code(packed=supplement is not None)))
    stock=inspect_boot.read_checked(run)
    check(key_dir.resolve()==key_dir and root.resolve()==root,'key directory')
    key_dir.mkdir(exist_ok=True)
    public=boot.net.identity(key_dir)[1]
    files,record=prep.assemble(state,stock,base,busy,ctrl,public,supplement,rows,internet=internet)
    warning=differences(state)
    binding=collect.digest(json.dumps([record['binding'],record['stock'],record['public'],
                                       ctrl,internet],sort_keys=True).encode())
    if expected is not None:
        check(expected==binding,'inspection changed')
    if warning:
        print(warning,flush=True)
    usage=run('/usr/bin/python3 -ISB -c '+shlex.quote("import shutil; print(shutil.disk_usage('/data').used)"))
    estimate=backup.recommended(int(usage.strip()),prep.kit.MEDIA[0],state['parts'])
    record['backup_estimate']=estimate
    stage_size=sum(map(len,stock.values()))+backup.META_ALLOWANCE
    print('Suggested free GiB including reserve:',(estimate+stage_size+(1<<30)-1)>>30,flush=True)
    print('Verified UOS, seven modules, two menu entries and offline inputs.')
    if action=='inspect':
        print('No target writes.')
        return {'estimate':estimate+stage_size,'warning':warning,'binding':binding,
                'data_gib':state['parts'][4][1]/2**21}
    backup.require_space(root,backup.RESERVE+backup.META_ALLOWANCE+stage_size)
    if warning:
        approve('COMPAT',warning)
    approve('STAGE')
    folder=Path(tempfile.mkdtemp(dir=root,prefix='machine-'))
    save_stock(folder,stock,record,prep.decode(state['table']))
    print('Private enrollment:',folder.name,flush=True)
    code=prep.staging_code(record)
    check(submit(code,(image,files)).strip()==b'KIRIN-STAGED','stage incomplete')
    backup.seal(folder/'staged.dpapi',collect.digest(code).encode())
    print('Boot files verified. No reboot requested. Select Ubuntu 22.04 Install RAM manually.')
    return folder.name


def run_session(folder,ssh,tmp,record,apply,*,connection=None,approve=confirm):
    info=record['info']
    table=info['table']
    check(collect.digest(prep.worker(info))==record['worker'],'installer source changed')
    path='/run/initramfs/factory22/session.py'
    loader=("import hashlib,sys; s=open('"+path+"','rb').read(); "
            "sys.exit(1) if hashlib.sha256(s).hexdigest()!='"+record['worker']+"' else "
            "exec(compile(s,'factory-session','exec'))")
    remote=inspect_boot.SUDO+'-- /usr/bin/python3 -ISBu -c '+shlex.quote(loader)+' '+table
    def invoke(action):
        if connection is not None:
            return connection.maintenance(remote,action)
        password=getpass.getpass('Maintenance password (hidden): ')
        r=sp.run([*ssh,remote],cwd=tmp,input=password.encode()+b'\n'+action+b'\n',
                 stdout=sp.PIPE,stderr=sp.DEVNULL)
        check(r.returncode==0,'RAM step stopped or disconnected. Do not replay. Inspect storage first.')
        return r.stdout.strip()
    finish_session(folder,ssh,tmp,record,apply,connection,approve,invoke)


def finish_session(folder,ssh,tmp,record,apply,connection,approve,invoke):
    info=record['info']
    table=info['table']
    check(not (folder/'started.dpapi').exists(),'already started')
    reply=invoke(b'preview')
    check(re.fullmatch(rb'KIRIN-PREVIEW [a-f0-9-]{36}',reply),'RAM check')
    session=str(uuid.UUID(reply.split()[1].decode())).encode()
    print('Offline filesystem, media and table preview passed.')
    if not apply:
        return
    def measure(cmd):
        if connection is None:
            return backup.measure_cli(ssh,tmp,cmd)
        connection.notify('正在只读试压缩三个分区，测算所需空间，期间不会传送文件内容。')
        return connection.run(cmd)
    parts=info['old']
    size=info['size']
    backup.plan_space(folder,table,record.get('backup_estimate'),measure,parts=parts,size=size)
    dest=Path(tempfile.mkdtemp(dir=folder,prefix='offline-'))
    print('Verifying current offline backup:',dest.name,flush=True)
    if connection is None:
        backup.save_stream(ssh,tmp,backup.sender(table,size=size),dest,table,parts=parts)
    else:
        connection.backup(backup.sender(table,size=size),dest,table,parts=parts)
    verified=backup.unseal(dest/'verified.dpapi')
    check(verified==backup.unseal(dest/'volumes.dpapi') and
          json.loads(verified)['table']==table and check_stock(folder)==record,'backup mismatch')
    backup.require_space(folder,backup.RESERVE)
    print('Keep AC connected. Data will shrink by 48 GiB. Slot eight will contain Ubuntu.')
    approve('INSTALL')
    backup.seal(folder/'started.dpapi',session)
    out=invoke(b'install '+session)
    check(out.endswith(b'KIRIN offline verification complete'),'no completion marker')
    backup.seal(folder/'completed.dpapi',session)
    print('Installation read back. No reboot requested. Select Ubuntu 22.04 Independent manually.')
