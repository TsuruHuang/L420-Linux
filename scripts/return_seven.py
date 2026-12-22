"""Private, enrolled L420 only. Temporary RAM entry after UOS reset. Not part of the installer."""
import argparse
import getpass
import json
import sys
from scripts import factory_install as fi, factory_media as media, independent_backup as ib
from trial import return_seven as merge

check=fi.check
store=fi.ROOT/'return-check'
source=fi.ROOT.parents[1]/'portable-v4'/'L420-Ubuntu-22.04'/'media'
NAMES=('kirin-return-base.gz','kirin-return-ram.gz','grub/custom.cfg')


def enrollment():
    rec=fi.check_stock(store)
    state=rec['state']
    expected,raw=ib.current_enrollment()
    check(state['marker'] and not state['required8'],'target marker')
    check(rec['info']['table']==ib.sha(raw) and state['8']==expected['volume']
          and state['5']==expected['data'] and tuple(state['media'])==fi.prep.kit.MEDIA,'wrong enrollment')
    # The already verified four-volume archive must still be present and decryptable.
    matches=[]
    for manifest in ib.ROOT.glob('backup-*/streams-verified.dpapi'):
        folder=manifest.parent
        check(folder.resolve()==folder,'archive location')
        meta=json.loads(fi.backup.unseal(manifest))
        if meta['format']==ib.CURRENT_VERSION and meta['expected']==expected:
            check(fi.backup.unseal(folder/'gpt-eight.dpapi')==raw,'backup table')
            check(tuple(v['number'] for v in meta['volumes'])==ib.CURRENT_ORDER,'backup coverage')
            for v in meta['volumes']:
                for index in range(v['count']):
                    part=folder/f"{v['number']}-{index:06}.dpapi"
                    check(part.is_file() and not part.is_symlink() and part.stat().st_size>0,'missing chunk')
            matches.append(folder)
    check(len(matches)==1,'require verified backup of this layout')
    for name in (fi.inspect_boot.KERNEL,fi.inspect_boot.EFI+'/grubaa64.efi',fi.inspect_boot.EFI+'/bootaa64.efi'):
        check(rec['stock'][name]==fi.prep.host.BASELINE[name]['sha256'],'boot baseline')
    after=merge.joined(raw)
    return rec,expected,merge.geometry(after,fi.prep.kit.SIZE//merge.B)


def layers(rec,expected,parts):
    state=rec['state']
    stock=fi.backup.unseal(store/'boot-1-0.dpapi')
    check(ib.sha(stock)==rec['stock'][fi.inspect_boot.MENU],'GRUB')
    menu=fi.boot.menu(stock,state['2'],state['3']).split(b"menuentry 'Ubuntu 22.04 Independent'",1)[0]
    menu=menu.replace(b'Install RAM',b'Return RAM').replace(b'kirin-factory-',b'kirin-return-')
    check(menu.count(b'menuentry ')==1 and menu.endswith(b'}\n') and
          all(n.encode() in menu for n in NAMES[:2]),'single maintenance entry')
    base,busy,rows=media.read(source)
    pack=fi.prep.load_pack(fi.ROOT/fi.prep.PACK_NAME)
    device=fi.prep.driver_bytes(pack)
    hisi={key:device.pop(key) for key in fi.prep.vendor_radio.HISI}
    device[fi.prep.pkg.LIB+'busybox']=busy
    public=fi.boot.net.identity()[1]
    check(ib.sha(public)==json.loads((fi.boot.net.DIR/'built.json').read_bytes())['client_public_sha256'],'pairing')
    net=fi.boot.network(device,hisi,rec['ctrl'],public,rows)
    cfg=dict(disk='sdd',parts=parts,recovery_parts=expected['parts'],data=state['5'],swap=state['7'],
             anchor=state['anchor'],volume=state['8'],bytes=state['media'][0],sha256=state['media'][1])
    entry,files=fi.boot.maintenance(cfg)
    key=fi.boot.ENTRY
    mode,src=files[key]
    check(src.count(b'.kirin-factory22')==1,'RAM source')
    src=src.replace(b'.kirin-factory22',b'.kirin-jammy-ram')
    compile(src,'return-ram','exec')
    files[key]=mode,src
    layer=fi.boot.split.maintenance.pack(entry,files)
    outputs={NAMES[0]:base+net,NAMES[1]:layer,NAMES[2]:menu}
    return {k:[len(v),ib.sha(v)] for k,v in outputs.items()},(source/media.RAM,dict(network=net,ram=layer,menu=menu))


UOS=r"""
import stat,subprocess,shutil
def require(ok):
    if not ok: raise SystemExit('check failed')
def matches(p,size,digest):
    st=p.lstat()
    require(p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0 and
            not st.st_mode&0o022 and st.st_size==size)
    h=hashlib.sha256()
    with p.open('rb') as src:
        for chunk in iter(lambda:src.read(4194304),b''): h.update(chunk)
    require(h.hexdigest()==digest)

checks=report()['checks']
require(all(v=='match' for k,v in checks.items() if k!='seven_partitions_and_mounts'))
require(os.getuid()==0 and any((p.parent/'type').read_text().strip()=='Mains' and p.read_text().strip()=='1'
        for p in Path('/sys/class/power_supply').glob('*/online')))
boot=Path('/boot')
for p in (boot,boot/'grub',Path('/data/root'),Path('/data/root/.kirin-jammy-ram')):
    st=p.lstat()
    require(p.resolve()==p and stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022)
for p,n in ((boot,2),(boot/'grub',2),(Path('/'),3),(Path('/data/root'),5)):
    require(p.stat().st_dev==os.stat('/dev/sdd'+str(n)).st_rdev)
with open('/dev/sdd','rb',buffering=0) as f:
    raw=f.read(24576)
    f.seek(-20480,2)
    raw+=f.read(20480)
require(hashlib.sha256(raw).hexdigest()==table_hash)
for n in (('2','3','5','7') if retire else ('2','3','5','7','8')):
    require(subprocess.check_output(['/sbin/blkid','-p','-o','value','-s','UUID','/dev/sdd'+n]).decode().strip()==state[n])
require(Path('/data/root').stat().st_ino==state['anchor'])
matches(Path('/data/root/.kirin-jammy-ram/jammy.squashfs'),*state['media'])
for name,digest in stock.items():
    require(hashlib.sha256(Path(name).read_bytes()).hexdigest()==digest)
require(list(items)==['kirin-return-base.gz','kirin-return-ram.gz','grub/custom.cfg'])
if stage:
    require(shutil.disk_usage('/boot').free>sum(s for s,h in items.values())+(200<<20))
    require(not any(boot.glob('kirin-*')) and all(not os.path.lexists(boot/n) for n in items))
    os.umask(0o077)
    import tempfile
    for name,(size,digest) in items.items():
        dest=boot/name
        fd,path=tempfile.mkstemp(dir=str(dest.parent),prefix='.return-')
        try:
            with os.fdopen(fd,'wb') as out:
                left=size
                while left:
                    block=sys.stdin.buffer.read(min(left,4194304))
                    require(block)
                    left-=out.write(block)
                out.flush()
                os.fsync(out.fileno())
            matches(Path(path),size,digest)
            if name=='grub/custom.cfg':
                require(not sys.stdin.buffer.read(1))
                subprocess.run(['/usr/bin/grub-script-check',path],check=True,stdout=subprocess.DEVNULL)
            os.link(path,str(dest))
            os.sync()
        finally:
            os.unlink(path)
        matches(dest,size,digest)
    os.sync()
for n,spec in items.items(): matches(boot/n,*spec)
if retire:
    require(not Path('/sys/class/block/sdd8').exists() and set(checks.values())=={'match'})
    require(set(p.name for p in boot.glob('kirin-*'))==set(list(items)[:2]))
    for name in reversed(list(items)):
        matches(boot/name,*items[name])
        require((boot/name).lstat().st_nlink==1)
        os.unlink(boot/name)
        os.sync()
    require(all(not os.path.lexists(boot/n) for n in items))
print('RETURN-RAM-VERIFIED')
"""


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['build','stage','audit','retire'])
    parser.add_argument('address',nargs='?')
    parser.add_argument('--user')
    args=parser.parse_args()
    rec,e,seven=enrollment()
    items,stream=layers(rec,e,seven)
    retire=args.action=='retire'
    table_hash=e['table']
    if retire:
        table_hash=fi.backup.unseal(store/'joined.dpapi').decode()
        check(items==json.loads(fi.backup.unseal(store/'return-boot.dpapi')),'different temporary files')
    code=fi.prep.probe('factory_readiness.py')+('\nstate,stock,table_hash,items,stage,retire='+
        repr((rec['state'],rec['stock'],table_hash,items,args.action=='stage',retire))+'\n'+UOS).encode()
    compile(code,'bridge','exec')
    print('Prepared RAM entry, MiB:', sum(v[0] for v in items.values())>>20,flush=True)
    if args.action=='build':
        return
    import re
    check(sys.stdin.isatty() and re.fullmatch('[A-Za-z_][A-Za-z0-9_.-]{0,63}',args.user),'user')
    target=args.user+'@'+fi.private(args.address)
    secret=getpass.getpass('UOS (hidden): ')
    run=fi.inspect_boot.command_runner(target,secret)
    check(run('printf "%s" "$SSH_CONNECTION"').decode().split()[0]==rec['ctrl'],'network')
    ticket=store/'return-boot.dpapi'
    if args.action=='stage':
        check(not ticket.exists(),'stage already attempted')
        fi.backup.seal(ticket,json.dumps(items).encode())
    result=fi.stock_command(target,secret,code,stream if args.action=='stage' else None)
    check(result.strip()==b'RETURN-RAM-VERIFIED','not confirmed')
    print('Temporary entry removed.' if retire else 'Temporary RAM menu verified. No reboot.')


if __name__=='__main__':
    main()
