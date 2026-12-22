"""Small, reversible overlay for the exact accepted GNOME layer."""
import gzip
import io
from pathlib import Path
import subprocess as sp
import tarfile

from lab.build import Cpio, check
from trial import gnome_build as g

PROOF = g.stage.CACHE/'tools-tested.json'


def randr(fetch=False):
    name = 'x11-xserver-utils'
    rec = g.stage.offline_net.inputs([name])[name]
    path = g.stage.CACHE/Path(rec['Filename']).name
    g.stage.desktop_stage.obtain(path, rec['Filename'], rec['SHA256'], fetch)
    g.stage.offline_net.verify(path, rec)
    raw = sp.check_output(['tar', '-xOf', path, 'data.tar.zst'])
    with tarfile.open(fileobj=io.BytesIO(raw)) as src:
        m = src.getmember('./usr/bin/xrandr')
        check(m.isfile() and 1024 < m.size < 256000, 'xrandr')
        return src.extractfile(m).read()


def entry():
    source = g.entry()
    check(source.count(b'trap - EXIT') == 1, 'entry changed')
    return source.replace(b'trap - EXIT', b"""cat /gnome-xrandr > /newroot/usr/bin/xrandr
/bin/busybox chmod 755 /newroot/usr/bin/xrandr
trap - EXIT""")


def controls():
    source = g.controls().decode()
    for before, after in [
            ("'WM_DELETE_WINDOW', root.iconify", "'WM_DELETE_WINDOW', root.destroy"),
            ("'最小化', root.iconify", "'关闭窗口', root.destroy"),
            # Keep the request socket alive until the radio helper has answered.
            ('replies), daemon=True', 'replies), daemon=False'),
            ('started = time.monotonic()', "started = float(os.environ['KIRIN_STARTED'])"),
            ('                root.destroy()\n                return',
             '                root.destroy()\n                raise SystemExit(42)')]:
        check(source.count(before) == 1, 'controls changed')
        source = source.replace(before, after)
    return source.encode()


def session():
    source = (g.HERE/'gnome_session.py').read_text(encoding='utf8')
    command = "sp.Popen(['python3', '-ISB', '/panel/desk_app.py', 'control'])"
    check(source.count(command) == 1, 'local control command')
    source = source.replace('    controls = '+command,
                            "    os.environ['KIRIN_STARTED'] = str(time.monotonic())\n    controls = "+command)
    # The desktop owns its lifetime. The Wi-Fi client is started only on explicit requests
    # after close, with the same local tty descriptor and unprivileged identity as before.
    source = source[:source.index('    while controls.poll() is None:')]+"""
    while True:
        if shell.poll() is not None or bus.poll() is not None:
            raise RuntimeError('GNOME stopped')
        terminal.poll()
        if controls is not None and controls.poll() is not None:
            (RUN/'ready').unlink(missing_ok=True)
            if controls.returncode == 42:
                return
            controls = None
        if controls is None and any((RUN/name).is_file() for name in ('open', 'leave')):
            controls = """+command+"""
        time.sleep(.25)


if __name__ == '__main__':
    main()
"""
    return source.encode()


def terminal():
    return (g.HERE/'desk_shell').read_bytes()+b"""
screenmode() {
    LC_ALL=C /usr/bin/xrandr --current | awk '/\\*/ { for(i=2;i<=NF;i++) if(index($i,"*")) {
        gsub(/[+*]/, "", $i); printf "  Display   %s   %s Hz (mode)\\n\\n", $1, $i
    }}'
}
screenmode
"""+br"""
arrows() {
    local key seq seen=''
    printf '  Press the four arrow keys. q stops this test.\n'
    while IFS= read -rsn1 key; do
        [[ $key = q ]] && return
        [[ $key = $'\e' ]] || continue
        IFS= read -rsn2 -t 1 seq || continue
        case $seq in
            '[A'|OA) echo UP ;;
            '[B'|OB) echo DOWN ;;
            '[C'|OC) echo RIGHT ;;
            '[D'|OD) echo LEFT ;;
            *) continue ;;
        esac
        [[ $seen = *"${seq:1}"* ]] || seen+=${seq:1}
        if (( ${#seen} == 4 )); then echo 'All four arrows OK'; return; fi
    done
}
printf '  arrows   test the four arrow keys\n\n'
"""


def panel():
    # Keep the original screen guard, permissions, libinput and static device model.
    code = (g.HERE/'panel.py').read_text(encoding='utf8')
    roles = """    if 'ID_INPUT_TOUCHPAD=1' in flags:
        return ['TOUCHPAD']
    if 'ID_INPUT_KEYBOARD=1' in flags:
        return ['KEYBOARD']
    if 'ID_INPUT_MOUSE=1' in flags and not flags.intersection(
            {'ID_INPUT_TABLET=1', 'ID_INPUT_TOUCHSCREEN=1', 'ID_INPUT_JOYSTICK=1'}):
        return ['MOUSE']
    return []
"""
    code = code[:code.index('    return [kind for kind')] + roles + code[code.index('\n\ndef configure():'):]
    # Static Xorg (no automatic input discovery) must not fall back to the legacy
    # XFree86 keycodes. Linux KEY_LEFT + 8 is X keycode 113, not right Alt.
    anchor = '        config += f"""\nSection "InputDevice"'
    check(code.count(anchor) == 1, 'keyboard configuration')
    code = code.replace(anchor, '''        keyboard = ('    Option "XkbRules" "evdev"\\n'
                    '    Option "XkbModel" "pc105"\\n'
                    '    Option "XkbLayout" "us"\\n') if role == 'KEYBOARD' else ''
'''+anchor).replace('    Option "Tapping" "on"', '{keyboard}    Option "Tapping" "on"')
    old = "    for name, role in inputs:\n        kind = 'CoreKeyboard' if role == 'KEYBOARD' else 'CorePointer'"
    check(code.count(old) == 1, 'input layout')
    code = code.replace(old, """    print('Detected mouse:', sum(role == 'MOUSE' for _, role in inputs))
    primary = set()
    for name, role in sorted(inputs, key=lambda r: r[1] == 'MOUSE'):
        kind = 'CoreKeyboard' if role == 'KEYBOARD' else 'CorePointer'
        if kind in primary:
            kind = 'SendCoreEvents'
        else:
            primary.add(kind)""")
    return code.encode()


def addon(fetch=False):
    c = Cpio()
    for name, body in [('gnome_session.py', session()), ('desk_app.py', controls()),
                       ('panel.py', panel()), ('desk_shell', terminal()), ('gnome-xrandr', randr(fetch)),
                       ('gnome-init', entry())]:
        c.add(name, body)
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, compresslevel=1, mtime=0)
