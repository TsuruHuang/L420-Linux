"""Windows plan and checked transition to two entries. Does not request a reboot."""
import ast
from functools import lru_cache
import json
import re
import shlex
import sys

from lab import jammy_shape
from lab.build import check
from scripts import collect, inspect_boot, jammy_daily_archive as backup, jammy_disk_check
from scripts import jammy_ram_host as ram, system_host, trial_host as host
from scripts.collect import digest
from trial import jammy_daily_build as field
from trial.system_build import replace


STATUS = r"""
def main(cfg):
    require(inspect()==cfg,'layout')
    require(Path('/sys/fs/ext4/sdd5/errors_count').read_text().strip()=='0','Data errors')
    require(not os.statvfs(str(DATA)).f_flag & os.ST_RDONLY,'Data read only')
    folder = ANCHOR/'.kirin-jammy-home-v1'
    require(not os.path.lexists(str(ANCHOR/'.kirin-jammy-home-v1.new')),'incomplete profile')
    present = os.path.lexists(str(folder))
    if present:
        for p, uid in ((folder,0),(folder/'ubuntu',1000)):
            st = p.lstat()
            require(stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode)==0o700 and
                    st.st_uid==st.st_gid==uid and st.st_dev==DATA.stat().st_dev,'profile directory')
        st = (folder/'account').lstat()
        require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode)==0o600 and
                st.st_uid==st.st_gid==0 and st.st_nlink==1 and st.st_dev==DATA.stat().st_dev
                and 40<=st.st_size<=256,'profile metadata')
    print('KIRIN-PROFILE',int(present))
main(json.loads(sys.argv[1]))
"""


def profile(run):
    device = json.loads(system_host.MANIFEST.read_text())['device']
    layout = {k:device[k] for k in ('disk','parts','anchor','data','swap','size')}
    source = system_host.program().split('def verify(')[0]+STATUS
    compile(source,'profile-check','exec')
    request = inspect_boot.SUDO+'-- /usr/bin/python3 -ISB -c '+shlex.quote(source)+' '+shlex.quote(json.dumps(layout))
    check(len(request)<7900,'profile check')
    found, = re.findall(rb'^KIRIN-PROFILE ([01])$',run(request),re.M)
    print('Profile metadata present:',int(found),flush=True)
    return found==b'1'


def program(source):
    code = source[:source.index('def wired(')] + '\nRETIRE='+repr(sorted(backup.RETIRE))+'\n'
    code += (host.BASE/'trial/jammy_daily_menu.py').read_text(encoding='utf8')
    code += '\n'+source[source.index('if __name__ =='):]
    compact = re.sub(r'^ +', lambda m: ' '*(len(m[0])//4), code, flags=re.M)
    check(ast.dump(ast.parse(code))==ast.dump(ast.parse(compact)), 'remote code changed')
    check(len(shlex.quote(compact))<7850, 'remote length')
    return compact


def menus(old):
    check(digest(old)==backup.OLD and old.count(b'menuentry ')==13, 'old menu')
    blocks = old.split(b'menuentry ')
    daily = replace(blocks[12],b'Ubuntu 22.04 Desktop',b'Ubuntu 22.04 Daily')
    daily = replace(daily,b"'kirin-disk'",b"'kirin-daily'")
    daily = replace(daily,b'/kirin-disk.gz',b'/kirin-daily.gz')
    daily = replace(daily,field.old.FLAGS.encode(),field.FLAGS.encode())
    def compact(first):
        data = b'menuentry '.join([blocks[0],first,blocks[3]])
        check(data.count(b'menuentry ')==2 and data.count(b' noresume ')==2 and
              b'Ubuntu 24.04 GNOME Desktop' in data and b'/kirin-reserve.gz' in data and
              all(name.encode() not in data for name in backup.RETIRE) and
              not any(k in data for k in (b'resume=',b'kirin_qemu',b'jammy_l420_lab',b'kirin_close')),
              'unsafe entry')
        return data
    return compact(daily), compact(blocks[11])


@lru_cache(maxsize=1)
def candidate(folder):
    check(folder.parent.resolve()==host.LOGS.resolve() and (folder/'boot.dpapi').is_file(), 'stock')
    previous = json.loads(backup.unseal('manifest',backup.MANIFEST))
    hashes = previous['hashes']
    old = backup.unseal('custom.cfg',backup.OLD)
    updated, fallback = menus(old)
    retired = {name:hashes.pop(name) for name in backup.RETIRE}
    for name, expected in retired.items():
        backup.unseal(name,expected)
    device = json.loads(system_host.MANIFEST.read_text())['device']
    cfg = dict(device,bytes=jammy_shape.PIN[0],sha256=jammy_shape.PIN[1])
    base = field.old.ram.native.system.home.base()
    check(device['disk']=='sdd' and device['parts']==field.old.ram.native.system.home.PARTS and
          digest(base)==hashes['kirin-ubuntu-net.gz'], 'target')
    archive = field.pack(*field.parts(cfg,base))
    def desc(data):
        return dict(size=len(data), sha256=digest(data))
    info = dict(stock=previous['stock'], keep=hashes, retired=retired, before=desc(old),
                menu=desc(updated),image=desc(archive),fallback=fallback.decode(),fallback_sha=digest(fallback))
    check(len(json.dumps(info))<8100 and 190000000<len(archive)<210000000, 'request')
    return info,archive,updated,field.signature(cfg,base)


def prepare(folder):
    info, archive, updated, proof = candidate(folder)
    evidence = json.loads((host.BASE/'evidence/jammy-daily.json').read_text())
    check(evidence['signature']==proof and evidence['menu']==info['menu'] and evidence['image']==info['image']
          and evidence['lab']==['password','save','codex','reboot','password','auto','document','codex','poweroff']
          and evidence['home_closed_twice'] and evidence['protected_unchanged'], 'simulation required')
    return info,archive,updated


def run(mode, folder, target, secret):
    runner = inspect_boot.command_runner(target,secret,timeout=600)
    host.verify_return(runner,folder)
    info = candidate(folder)[0] if mode in ('compact','fallback') else prepare(folder)[0]
    if mode in ('compact','install'):
        check(b'KIRIN-READY' in runner("""set -e
test "$(findmnt -nro SOURCE -M /data)" = /dev/sdd5
test "$(cat /sys/fs/ext4/sdd5/errors_count)" = 0
grep -qsx 1 /sys/class/power_supply/*/online
echo KIRIN-READY""").splitlines(), 'Data or AC')
        ram.transfer(target,secret,'check',info['before']['sha256'] if mode=='compact' else info['fallback_sha'])
    if mode=='install':
        check(not profile(runner),'profile already exists')
    host.operate(target,secret,mode,folder,'jammy-daily')
    if mode=='install':
        host.operate(target,secret,'verify',folder,'jammy-daily')
    if mode in ('compact','remove'):
        host.operate(target,secret,'fallback',folder,'jammy-daily')
    if mode=='verify':
        profile(runner)
    print('Checked. No reboot requested.',flush=True)


if __name__=='__main__':
    from scripts import jammy_daily_host as canonical
    folder, = [p.parent for p in host.LOGS.glob('*-stock/boot.dpapi')]
    mode, = sys.argv[1:]
    check(mode in ('plan','verify','install','remove','compact','fallback'), 'mode')
    host.remote_program('jammy-daily')
    if mode=='plan':
        desc,_,_,proof = canonical.candidate(folder)
        print(json.dumps(dict(signature=proof,menu=desc['menu'],image=desc['image'])))
        print('Archived bytes',sum(len(backup.unseal(k,v)) for k,v in desc['retired'].items()))
    else:
        canonical.run(mode,folder,*jammy_disk_check.login())
