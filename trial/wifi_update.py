"""In-place Independent update. Keep the known-good form as a separate fallback."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import tempfile

BIN = Path('/usr/local/bin/wifi')
FALLBACK = Path('/usr/local/lib/kirin/wifi-before-nearby')
OLD = '0c703e63d800503739e1a482a3d7a20733ac7cafeedfdb75c92e09711c482f95'
BRIDGE = Path('/usr/local/lib/kirin/nearby.py')
SOCKET = Path('/etc/systemd/system/kirin-nearby.socket')
SERVICE = SOCKET.with_suffix('.service')
V1 = {
    BIN: '7db38d20ad99153e6ab48b6c11984704d11899143a8d7df5843c5338cc85c4dc',
    BRIDGE: '3e72d204819a6e91a104ab7a29d83d2b8504bc1d59561e23fd2af0ee06a78f78',
}
UNITS = {
    SOCKET: b"""[Unit]
Description=Kirin Wi-Fi nearby network requests
ConditionKernelCommandLine=kirin_partition
[Socket]
ListenStream=/run/kirin-nearby
SocketGroup=ubuntu
SocketMode=0660
RemoveOnStop=yes
[Install]
WantedBy=sockets.target
""",
    SERVICE: b"""[Unit]
Description=Kirin Wi-Fi nearby networks
ConditionKernelCommandLine=kirin_partition
[Service]
ExecStart=/usr/bin/python3 -ISB /usr/local/lib/kirin/nearby.py
NoNewPrivileges=yes
CapabilityBoundingSet=
RestrictAddressFamilies=AF_UNIX
UMask=0077
LimitCORE=0
StandardOutput=null
StandardError=null
""",
}


def check(condition):
    if not condition:
        raise RuntimeError('unexpected Independent state')


def publish(path, data, mode, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        tmp = Path(output.name)
        output.write(data)
        os.fchmod(output.fileno(), mode)
        output.flush()
        os.fsync(output.fileno())
    try:
        if replace:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    check(path.read_bytes() == data)


def system(*args):
    subprocess.run(['/usr/bin/systemctl', *args], check=True, timeout=20)


def verify_list():
    import socket
    import json
    # The helper only accepts the GNOME user, including during deployment.
    child = os.fork()
    if child == 0:
        os.setgroups([])
        os.setgid(1000)
        os.setuid(1000)
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(12)
            client.connect('/run/kirin-nearby')
            client.sendall(b'list\n')
            reply = json.loads(client.makefile('rb').readline(65536))
            check(isinstance(reply['rows'], list) and reply['active'] and reply['bound']
                  and 'security' in reply)
            os._exit(0)
    check(os.waitpid(child, 0)[1] == 0)


def upgrade(gui, bridge):
    check(all(p.read_bytes() == b for p, b in UNITS.items()))
    check(Path('/run/kirin-nearby').is_socket())
    system('is-enabled', SOCKET.name)
    check(subprocess.run(['/usr/bin/systemctl','is-active','--quiet',SERVICE.name]).returncode == 3)
    previous = {}
    for path, digest in V1.items():
        backup = FALLBACK.parent/(path.name+'.v1')
        data = path.read_bytes()
        check(hashlib.sha256(data).hexdigest() == digest and path.stat().st_uid == 0)
        if not os.path.lexists(backup):
            publish(backup, data, 0o600)
        check(backup.resolve() == backup and backup.stat().st_uid == 0 and
              backup.read_bytes() == data)
        previous[path] = data
    try:
        publish(BRIDGE, bridge, 0o644, True)
        verify_list()
        publish(BIN, gui, 0o755, True)
    except Exception:
        for path, data in previous.items():
            publish(path, data, 0o755 if path == BIN else 0o644, True)
        raise
    print('WIFI-UPGRADED', hashlib.sha256(BIN.read_bytes()).hexdigest())


def run(gui, bridge, restore):
    check(os.getuid() == 0 and 'kirin_partition' in Path('/proc/cmdline').read_text().split()
          and Path('/etc/kirin/partition-v1').read_bytes() == b'jammy-independent-1\n'
          and subprocess.check_output(['findmnt','-no','SOURCE,FSTYPE','-M','/']).split()
          == [b'/dev/sdd8', b'ext4'] and Path('/run/kirin-radio').is_socket())
    compile(gui, 'wifi', 'exec')
    compile(bridge, 'bridge', 'exec')
    files = {BRIDGE: bridge, **UNITS}
    for path in [BIN, FALLBACK, *files]:
        check(path.resolve() == path and path.parent.stat().st_uid == 0
              and not path.parent.stat().st_mode & 0o022)
    updating = not restore and SOCKET.exists()
    original = FALLBACK if restore or updating else BIN
    st = original.lstat()
    check(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o755
          and hashlib.sha256(original.read_bytes()).hexdigest() == OLD)
    if updating:
        return upgrade(gui, bridge)
    if restore:
        check(BIN.read_bytes() == gui and all(p.read_bytes() == b for p, b in files.items()))
        check(subprocess.run(['/usr/bin/systemctl', 'is-active', '--quiet', SERVICE.name]).returncode == 3)
        publish(BIN, original.read_bytes(), 0o755, True)
        system('disable', '--now', SOCKET.name)
        for path in files:
            path.unlink()
        system('daemon-reload')
        print('RESTORED')
        return
    check(all(not os.path.lexists(p) for p in [*files, '/run/kirin-nearby',
          SOCKET.parent/'sockets.target.wants'/SOCKET.name]))
    if not FALLBACK.exists():
        publish(FALLBACK, original.read_bytes(), 0o755)
    check(FALLBACK.read_bytes() == BIN.read_bytes() and FALLBACK.stat().st_uid == 0
          and stat.S_IMODE(FALLBACK.stat().st_mode) == 0o755)
    for path, data in files.items():
        publish(path, data, 0o644)
    system('daemon-reload')
    system('enable', '--now', SOCKET.name)
    system('is-active', SOCKET.name)
    check(Path('/run/kirin-nearby').is_socket())
    verify_list()
    publish(BIN, gui, 0o755, True)
    print('WIFI-READY', hashlib.sha256(BIN.read_bytes()).hexdigest())
