"""Synthetic ARM64 exchange, interruption rollback and exact retirement. No attached disks."""
from lab import daily_kc_ram as ram
from scripts import noble_compact as host

TEST=ram.TEST.split(b'home=Path(')[0]+br'''
code=Path('/worker').read_bytes()
assert code.count(b'(32 if kind==\'system\' else 16)<<30')==1
exec(code.replace(b'(32 if kind==\'system\' else 16)<<30',b'8192'))
powered=lambda:None
SIZES={'system':4096,'home':4096}
base=Path('/tmp')
root=base/'root'
boot=base/'boot'
root.mkdir(mode=0o700)
boot.mkdir(mode=0o700)
os.umask(0o077)
for name,n in ((LIVE,8192),(OTHER,4096)):
    p=root/name
    p.mkdir(mode=0o700)
    for key in SIZES:
        (p/(key+'.img')).write_bytes(bytes(n))
def cmd(*args):
    assert args[:2]==('losetup','-j')
    return b''
def header(path):
    return {'blocks':path.stat().st_size//4096},path.stem
proof=hashlib.sha256(json.dumps([root.stat().st_ino,'system','home']).encode()).hexdigest()
spec=dict(old=b'old',new=b'new',original={},proof=proof)
(boot/LAYER).write_bytes(spec['old'])
(boot/'unchanged').write_bytes(b'keep')
state=dict(original=pair(root/LIVE,spec,False),small=pair(root/OTHER,spec,True))
replace=os.replace
def failed(src,dest):
    raise OSError('test only')
os.replace=failed
try:swap_config(root,boot,spec,state)
except OSError:pass
else:raise AssertionError('unexpected success')
finally:os.replace=replace
assert (boot/LAYER).read_bytes()==b'old'
pair(root/LIVE,spec,False,state['original'])
pair(root/OTHER,spec,True,state['small'])
swap_config(root,boot,spec,state)
assert (boot/LAYER).read_bytes()==b'new'
extra=root/OTHER/'extra'
extra.write_bytes(b'keep')
try:release(root,spec,state)
except ValueError:pass
else:raise AssertionError('unexpected deletion')
assert extra.read_bytes()==b'keep' and len(list(extra.parent.iterdir()))==3
extra.unlink()
release(root,spec,state)
assert not (root/OTHER).exists() and (boot/'unchanged').read_bytes()==b'keep'
pair(root/LIVE,spec,True,state['small'])
print('NOBLE-COMPACT-OK')
'''


if __name__=='__main__':
    init=ram.INIT.replace(b'/bin/busybox cp /kc /newroot/home/ubuntu/bin/kc',
                          b'/bin/busybox cp /kc /newroot/worker')
    ram.run(host.program().encode(),init,TEST,b'NOBLE-COMPACT-OK')
