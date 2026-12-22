"""Only boot the already installed Jammy desktop, without changing the original attachment."""
from hashlib import sha256
from trial import jammy_disk_build as old
from trial.system_build import replace

FLAGS=old.FLAGS+' kirin_close'
pack=old.pack
KEY=old.KEY


def parts(cfg, base):
    entry,files=old.parts(cfg,base)
    entry=replace(entry,b'Ubuntu 22.04 Desktop',b'Ubuntu 22.04 Guarded Desktop')
    src=files[KEY][1]
    def cut(first,last):
        return src[src.index(first):src.index(last,src.index(first))]

    def read(name):
        return (old.ram.HERE/name).read_bytes().replace(b'\r\n',b'\n')

    init=read('system_init.py')
    drain=replace(init[init.index(b'def drain():'):init.index(b'def stop():')],
                  b"'kirin_system'",b"'kirin_close'")
    reserve=replace(read('home_reserve.py'),b"'home.img'",b"'desktop.recovered-02'")
    boot=(src[:src.index(b'def load(')]+cut(b'def radio():',b'def configure(')+
          b'require = check\n'+cut(b'def detach(',b'def release():')+
          cut(b'def report(',b"if __name__")+drain+reserve+b'\n'+read('jammy_close.py'))
    boot=replace(boot,b'/desktop.img',b'/desktop.recovered-02')
    boot=replace(boot,b'def verify_file():',b'def verify_file(detached=False):')
    boot=replace(boot,b'and st.st_blocks*512 >= st.st_size',b'and (detached or st.st_blocks*512 >= st.st_size)')
    compile(boot,'supervisor','exec')
    files[KEY]=(0o600,boot)
    del files['shutdown']
    return entry,files


def signature(cfg,base):
    public=dict(cfg,data='',swap='',anchor=0,disk='',parts=[],volume='',capacity=0)
    return sha256(FLAGS.encode()+pack(*parts(public,base))).hexdigest()
