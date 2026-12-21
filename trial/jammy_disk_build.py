"""Build a separate, enrolled persistent desktop. No disk creation or recovery."""
from hashlib import sha256
import json

from trial import jammy_ram_build as ram, jammy_retry_build as retry, jammy_login
from trial.system_build import replace

FLAGS = retry.FLAGS.replace('kirin_jammy_ram','kirin_jammy_login')
pack = retry.pack
KEY = 'usr/local/sbin/kirin-system'


def assemble(preview):
    helpers = preview[:preview.index(b'def boot():')]
    helpers = replace(helpers,b"['', *map(str, range(1, 8))]",b"('1','2','3','4','6','7')")
    helpers = replace(helpers,b'    holder.mkdir(mode=0o700)\n',b'')
    helpers = replace(helpers,b'Data unmounted. RAM ONLY.',b'Installation media verified.')
    helpers = replace(helpers,b'def configure():',b'def configure(password):')
    helpers = helpers.replace(b'jammy-ram\\n',b'jammy-desktop\\n')
    helpers = replace(helpers,b'AutomaticLoginEnable=True\\nAutomaticLogin=ubuntu\\n',b'AutomaticLoginEnable=False\\n')
    helpers = replace(helpers,b"'-U','-s','/bin/bash','-c','Ubuntu RAM','ubuntu')",
                      b"""'-U','-G','sudo,adm,audio,video,plugdev','-s','/bin/bash','-c','Ubuntu','ubuntu')
        sp.run(['chroot',str(root),'/usr/sbin/chpasswd'],input=b'ubuntu:'+password+b'\\n',
               stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True,timeout=90)""")
    enter = preview[preview.index(b"    cmd('mount','-t','tmpfs','-o','mode=755"):preview.index(b"if __name__")]
    enter = replace(enter,b'Starting Ubuntu 22.04 desktop in RAM.',b'Starting Ubuntu 22.04 login.')
    prior = (ram.HERE/'l420_boot.py').read_bytes().replace(b'\r\n',b'\n')
    setup = prior[prior.index(b'def create_password():'):prior.index(b'def install():')]
    detach = prior[prior.index(b'def detach('):prior.index(b'def close():')]
    body = (ram.HERE/'jammy_disk.py').read_bytes().replace(b'\r\n',b'\n')
    result = (helpers + b'require = check\n' + setup + detach + b'def enter():\n' + enter + body)
    compile(result,'persistent-boot','exec')
    return result


def parts(cfg, base):
    entry, files = retry.parts(cfg,base)
    entry = replace(entry,b'kirin_jammy_ram',b'kirin_jammy_login')
    entry = replace(entry,b'Ubuntu 22.04 RAM preview',b'Ubuntu 22.04 Desktop')
    boot = assemble(files[KEY][1])
    files[KEY]=(0o600,boot)
    files['shutdown']=(0o755,b'#!/usr/bin/python3 -ISBu\n'+boot)
    files['etc/kirin/preview.json']=(0o600,json.dumps(
        {k:cfg[k] for k in (*ram.KEYS,'volume','capacity')},sort_keys=True).encode())
    wifi='payload/usr/local/bin/wifi'
    files[wifi]=(0o755,jammy_login.form(files[wifi][1]))
    files['payload/etc/xdg/autostart/kirin-wifi.desktop']=(0o644,
        b'[Desktop Entry]\nType=Application\nName=Kirin Wi-Fi\nExec=/usr/local/bin/wifi --login\n')
    lease='payload/usr/local/lib/kirin/lease'
    files[lease]=(0o755,replace(files[lease][1],b"['/','overlay']",b"['/','ext4']"))
    for k,(mode,src) in files.items():
        if k.startswith('payload/'):
            files[k]=(mode,src.replace(b'kirin_jammy_ram',b'kirin_jammy_login'))
    return entry,files


def signature(cfg,base):
    public = dict(cfg,data='',swap='',anchor=0,disk='',parts=[],volume='',capacity=0)
    return sha256(FLAGS.encode()+pack(*parts(public,base))).hexdigest()
