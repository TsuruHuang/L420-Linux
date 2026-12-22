"""Opt-in, bounded SSH diagnostics. Preserve every accepted lower layer."""
import gzip
import io
import lzma
from pathlib import Path
import subprocess as sp
import tarfile

from lab.build import Cpio, check
from scripts import desktop_stage as s
from scripts.collect import digest
from trial import gnome_tools as t

g = t.g
PROOF = g.stage.CACHE/'debug-tested.json'


def glxinfo(fetch=False):
    record = None
    for suite, sha in s.UNIVERSE.items():
        s.v.check_signature(s.v.ARCHIVE, 'ubuntu-archive-keyring.gpg', suite+'.release')
        index = (s.CACHE/('universe.xz' if suite == 'noble' else 'universe-updates.xz')).read_bytes()
        release = (s.v.REF/(suite+'.release')).read_text(encoding='utf8').splitlines()
        check(digest(index) == sha and any(line.split() == [sha, str(len(index)),
              'universe/binary-arm64/Packages.xz'] for line in release), 'index')
        for item in s.v.packages(lzma.decompress(index).decode()):
            if item['Package'] == 'mesa-utils-bin':
                record = item
    check(record and record['Architecture'] == 'arm64' and '..' not in record['Filename']
          and record['Filename'].startswith('pool/universe/m/mesa-demos/'), 'mesa utilities')
    path = g.stage.CACHE/Path(record['Filename']).name
    s.obtain(path, record['Filename'], record['SHA256'], fetch)
    s.net.verify(path, record)
    raw = sp.check_output(['tar', '-xOf', path, 'data.tar.zst'])
    with tarfile.open(fileobj=io.BytesIO(raw)) as src:
        member, = [m for m in src if m.isfile() and m.name.endswith('/glxinfo.aarch64-linux-gnu')]
        return src.extractfile(member).read()


def entry():
    body = t.entry()
    anchor = b'trap - EXIT'
    check(body.count(anchor) == 1, 'GNOME init')
    return body.replace(anchor, b"""for file in desk_debug.py desk_report.py gnome-sshd.conf glxinfo gui.rc; do
    cat "/$file" > "/newroot/panel/$file"
done
/bin/busybox chmod 755 /newroot/panel/glxinfo
tar -xOf /network.tar etc/kirin/authorized_keys > /newroot/panel/debug.pub
trap - EXIT""")


def supervisor():
    code = g.runtime().decode()
    start = '            run_desktop(server)'
    check(code.count(start) == 1, 'GNOME session')
    code = code.replace('if elapsed >= LIMIT:', """if Path('/run/gnome-debug-active').exists():
                start = time.monotonic()
            elif elapsed >= LIMIT:""")
    code = code[:code.index('        launch_radio()')] + '''        launch_radio()
    except Exception as exc:
        print('KIRIN GNOME STOP', type(exc).__name__, str(exc)[:70])
        while P['console']() is not True:
            print('GNOME unavailable. Type exit to restart.')
        ctypes.CDLL(None).reboot(0x01234567)
        return
    reload = False
    while True:
        try:
            if reload:
                P['configure']()
            for name in ('ready', 'started', 'leave', 'open', 'local-bus'):
                (RUN/name).unlink(missing_ok=True)
            display()
        except Exception as exc:
            print('KIRIN GNOME STOP', type(exc).__name__, str(exc)[:70])
        print('Type gui for GNOME again, exit to reboot.')
        result = P['console']()
        if result == 'gui':
            reload = True
            continue
        if result is True:
            ctypes.CDLL(None).reboot(0x01234567)
        return


''' + code[code.index("if __name__ == '__main__'"):]
    return code.replace(start, """            broker = sp.Popen(['python3','-ISB','/panel/desk_debug.py','service'],
                              stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                              start_new_session=True)
            try:
                run_desktop(server)
            finally:
                stop(broker)""").encode()


def addon():
    c = Cpio()
    conf = (g.HERE/'ssh-local.conf').read_text().replace('/run/kirin-ssh/', '/run/gnome-sshd/')
    conf = conf.replace('/etc/kirin/authorized_keys', '/panel/debug.pub')
    conf += """MaxSessions 2
LoginGraceTime 20
SetEnv DISPLAY=:7 XAUTHORITY=/panel/auth XDG_RUNTIME_DIR=/run/desk LANG=C.UTF-8
"""
    c.add('gnome-sshd.conf', conf.encode())
    c.add('gnome.py', supervisor())
    panel = t.panel().replace(b"'--norc'", b"'--rcfile', '/panel/gui.rc'")
    panel = panel.replace(b'return os.waitpid(pid, 0)[1] == 0',
                          b"status = os.waitpid(pid, 0)[1]\n    return 'gui' if status == 42 << 8 else status == 0")
    c.add('panel.py', panel)
    c.add('gui.rc', b"unset HISTFILE\ngui() { exit 42; }\n")
    controls = t.controls().decode().replace('nonlocal busy, last\n', 'nonlocal busy, last, started\n')
    c.add('desk_app.py', controls.replace("        for kind in ('open', 'leave'):", """        if Path('/run/gnome-debug-active').exists():
            started = time.monotonic()
            timer.config(text='SSH 调试中    计时暂停    在调试终端按回车关闭')
        for kind in ('open', 'leave'):""").encode())
    c.add('gnome-init', entry())
    c.add('desk_shell', t.terminal()+b"""
debug() { python3 -ISB /panel/desk_debug.py; }
echo '  debug    optional paired SSH and SFTP (keep open, Enter to stop)'
""")
    for name in ('desk_debug.py', 'desk_report.py'):
        c.add(name, (g.HERE/name).read_bytes())
    c.add('glxinfo', glxinfo())
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, compresslevel=1, mtime=0)
