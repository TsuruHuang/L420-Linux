"""Isolated ARM64 tests. Private tmpfs fixtures only, no desktop files or disks."""
from lab import daily_kc_ram as ram
from scripts import noble_retire as host


TEST=ram.TEST.split(b'home=Path(')[0]+br'''
exec(Path('/worker').read_bytes())
os.umask(0o077)
personal=Path('/run/user/1000')
system=Path('/tmp')
assert system.is_mount() and personal.is_mount()
def refuse(action):
    try:action()
    except ValueError:return
    raise AssertionError('unexpected acceptance')
media=personal/TARGET['home']
media.mkdir(mode=0o700)
os.chown(media,1000,1000)
layers={}
for name in ('minimal.squashfs','minimal.zh.squashfs'):
    item=media/name
    item.write_bytes(name.encode())
    os.chown(item,1000,1000)
    layers[name]=(len(name),fingerprint(item))
keep=personal/'keep'
keep.write_bytes(b'personal')
extra=media/'other'
extra.symlink_to(keep)
refuse(lambda:clear(personal,'home','sim',layers))
extra.unlink()
wrong=dict(layers)
wrong['minimal.squashfs']=(1,'wrong')
refuse(lambda:clear(personal,'home','sim',wrong))
assert len(list(media.iterdir()))==2
snapshot=preserved(personal,'home')
clear(personal,'home','sim',layers)
assert not media.exists() and keep.read_bytes()==b'personal' and preserved(personal,'home')==snapshot
good=system/'.workstation-v1'
old=system/TARGET['system']
for path in (system,good,old):
    (path/'etc/kirin').mkdir(parents=True)
    (path/'etc/kirin/system-id').write_bytes(b'sim')
(good/'etc/kirin/workstation-copy').write_bytes(b'1')
(good/'etc/kirin/workstation-v1').write_bytes(b'1')
(good/'usr/bin').mkdir(parents=True)
exe=good/'usr/bin/gnome-shell'
exe.write_bytes(b'GNOME')
(old/'etc/kirin/installed').write_bytes(b'sim')
(old/'link').symlink_to(exe)
refuse(lambda:clear(system,'system','wrong',layers))
refuse(lambda:clear(system,'system','sim',layers))
snapshot=preserved(system,'system')
# Only this disposable VM substitutes the production file count and block count.
fixture=Path('/worker').read_bytes().replace(b'==116029',b'==6').replace(b'==4446961664',b'>0')
exec(fixture)
os.link(exe,old/'external')
refuse(lambda:clear(system,'system','sim',layers))
(old/'external').unlink()
clear(system,'system','sim',layers)
assert not old.exists() and exe.read_bytes()==b'GNOME' and preserved(system,'system')==snapshot
print('NOBLE-RETIRE-OK')
'''


if __name__=='__main__':
    init=ram.INIT.replace(b'/bin/busybox cp /kc /newroot/home/ubuntu/bin/kc',
                          b'/bin/busybox cp /kc /newroot/worker')
    ram.run(host.program().encode(),init,TEST,b'NOBLE-RETIRE-OK')
