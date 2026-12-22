"""Exercise menu replacement and confined cleanup in a synthetic ARM64 ramdisk."""
from lab import daily_kc_ram as ram
from tests.test_daily_retire import sample

TEST = ram.TEST.split(b'home=Path(')[0]+br'''
import hashlib
base=Path('/tmp/fixture')
base.mkdir()
boot=base/'boot'
(boot/'grub').mkdir(parents=True)
menu=boot/'grub/custom.cfg'
menu.write_bytes(sample)
def sha(raw):return hashlib.sha256(raw).hexdigest()
spec=dict(before=sha(sample),after=sha(reduced),removed={n:sha(n.encode()) for n in DROP})
for n in DROP: (boot/n).write_bytes(n.encode())
(boot/'kirin-check8-r1.gz').write_bytes(b'keep')
assert rewrite(boot,spec)==reduced
try:publish(boot,dict(spec,after='wrong'))
except RuntimeError:pass
else:raise AssertionError('wrong digest accepted')
assert menu.read_bytes()==sample
publish(boot,spec)
assert menu.read_bytes()==reduced and all(not (boot/n).exists() for n in DROP)
assert (boot/'kirin-check8-r1.gz').read_bytes()==b'keep'
home=base/'.kirin-jammy-home-v1/ubuntu'
home.mkdir(parents=True,mode=0o700)
os.chown(home,1000,1000)
account=home.parent/'account'
account.write_bytes(b'keep')
(home/'test').mkdir()
(home/'test/file').write_bytes(b'discard')
(home/'link').symlink_to(account)
before=contents(home)
(home/'new').write_bytes(b'new')
try:clear(home,before)
except RuntimeError:pass
else:raise AssertionError('changed tree accepted')
assert (home/'test/file').is_file()
clear(home,contents(home))
assert home.is_dir() and account.read_bytes()==b'keep' and not list(home.iterdir())
print('RETIRE-OK')
'''


if __name__=='__main__':
    from scripts.daily_retire import reduced
    script=(ram.home_build.HERE/'daily_retire.py').read_bytes().replace(b'\r\n',b'\n')
    init=ram.INIT.replace(b'/bin/busybox cp /kc /newroot/home/ubuntu/bin/kc',b'/bin/busybox cp /kc /newroot/worker')
    tests=TEST.replace(b'import hashlib',b"exec(Path('/worker').read_bytes())\nimport hashlib",1)
    inputs=('sample='+repr(sample())+'\nreduced='+repr(reduced(sample()))+'\n').encode()
    ram.run(script,init,inputs+tests,b'RETIRE-OK')
