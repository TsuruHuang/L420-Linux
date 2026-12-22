"""Synthetic ARM64 Ramdisk: exercise the local install without sudo or networking."""
from lab import daily_kc_ram as ram


INIT = ram.INIT.replace(b'-xpf /kit.tar', b'--no-same-owner -xpf /kit.tar').replace(
    b'/newroot/home/ubuntu/bin/kirin-tools-v1', b'/newroot/opt/kirin-codex').replace(
    b'/bin/busybox cp /kc /newroot/home/ubuntu/bin/kc',
    b'''mkdir -p /newroot/home/ubuntu/bin /newroot/usr/local/lib
/bin/busybox cp /kc /newroot/home/ubuntu/bin/codex
/bin/busybox cp /kc /newroot/home/ubuntu/bin/rg''')

TEST = ram.TEST.split(b"for p in [home,")[0] + br'''
cli=home/'bin/codex'
app=runpy.run_path(str(cli))
real_run=subprocess.run
def simulated_admin(argv, **kw):
    assert argv==('/usr/bin/sudo','--','/usr/bin/cp','-an','/opt/kirin-codex','/usr/local/lib/')
    return real_run(argv[2:],**kw)
tty=os.isatty
try:
    os.isatty=lambda fd: True
    subprocess.run=simulated_admin
    app['prepare']()
finally:
    os.isatty=tty
    subprocess.run=real_run
print('LOCAL-COPY')
''' + ram.TEST.split(b"home=Path('/home/ubuntu')")[1].split(b"path=home/")[0] + br'''
def output(*argv):
    return subprocess.check_output(argv, timeout=45).strip()
assert output(cli,'--version')==b'codex-cli 0.178.0'
assert b'codex exec' in output(cli,'exec','--help')
assert output(cli,'sandbox','--','python3','-c','print(6*7)')==b'42'
Path('sample.txt').write_text('look here\n')
assert output(home/'bin/rg','-n','look','sample.txt')==b'1:look here'
assert output(cli,'sandbox','--','rg','-n','look','sample.txt')==b'1:look here'
print('LOCAL-SEARCH-OK')
'''


if __name__ == '__main__':
    src=(ram.home_build.HERE/'daily_local.py').read_bytes().replace(b'\r\n',b'\n')
    ram.run(src, INIT, TEST, b'LOCAL-SEARCH-OK')
