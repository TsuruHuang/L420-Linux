"""Launch the verified L420 speaker helper in a transient, unprivileged service."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess as sp
import tempfile
import time

BASE = Path('/usr/local/lib/kirin/sound-v1')
RUNTIME = Path('/run/user/1000')
DEVICES = ('smartpakit', 'muteled', 'codec_hifi_misc')
BIN = BASE / 'hwaudioservice-alt'
SHA = '9f10f5ab6131ca666abe2b9c1784f926e9d48f7f643763592af423f207ab6918'
SINK = 'alsa_output.0.analog-stereo'
CARD = ('module-alsa-card', 'device_id=0',
        'profile_set=/usr/local/lib/kirin/sound-v1/pulse-huawei-6-channels.conf',
        'profile=output:analog-stereo', 'rate=48000', 'fragments=2', 'fragment_size=3840',
        'tsched=0', 'mmap=0', 'use_ucm=0')


def require(test):
    if not test:
        raise RuntimeError('unexpected Independent audio state')


def validate():
    require(os.getuid() == 0 and 'kirin_partition' in Path('/proc/cmdline').read_text().split())
    require(Path('/etc/kirin/partition-v1').read_bytes() == b'jammy-independent-1\n')
    require(Path('/proc/asound/card0/id').read_text().strip() == 'dacombinev5mach')
    require(BASE.resolve() == BASE)
    for p in (*BASE.parents, BASE, *BASE.rglob('*')):
        info = p.lstat()
        require(info.st_uid == 0 and not info.st_mode & 0o022 and
                (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)))
    require(hashlib.sha256(BIN.read_bytes()).hexdigest() == SHA)
    require(RUNTIME.resolve() == RUNTIME and RUNTIME.stat().st_uid == 1000)


def pulse(*args):
    env = {'LC_ALL': 'C', 'HOME': '/home/ubuntu', 'PATH': '/usr/bin:/bin',
           'XDG_RUNTIME_DIR': str(RUNTIME), 'PULSE_SERVER': 'unix:' + str(RUNTIME / 'pulse/native')}
    return sp.check_output(['/usr/bin/pactl', *args], env=env, user=1000, group=1000,
                           extra_groups=[], stdin=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3).decode()


def properties(folder):
    # Keep the real device nodes and machine tables root-only. The temporary
    # sources live inside a root-only directory until systemd binds them.
    dmi = Path('/sys/firmware/dmi/tables/DMI')
    require(dmi.is_file() and 0 < dmi.stat().st_size < 8192)
    (folder / 'DMI').write_bytes(dmi.read_bytes())
    (folder / 'DMI').chmod(0o444)
    binds = []
    for name in DEVICES:
        d = Path('/dev') / name
        st = d.lstat()
        require(stat.S_ISCHR(st.st_mode) and st.st_uid == 0 and os.major(st.st_rdev) == 10)
        os.mknod(folder / name, stat.S_IFCHR | 0o600, st.st_rdev)
        os.chown(folder / name, 1000, 1000)
        binds.append(f'{folder/name}:{d}')
    return [
        'User=ubuntu', 'Group=ubuntu', 'Type=exec', 'Restart=no', 'TimeoutStopSec=4s',
        'TimeoutStartSec=12s', 'LimitCORE=0', 'UMask=0077', 'NoNewPrivileges=yes',
        'CapabilityBoundingSet=', 'PrivateTmp=yes', 'ProtectHome=tmpfs', 'ProtectSystem=strict',
        'RuntimeDirectory=kirin-amp', 'RuntimeDirectoryMode=0700', 'RestrictAddressFamilies=AF_UNIX',
        'BindsTo=user@1000.service', 'After=user@1000.service',
        f'BindReadOnlyPaths={BASE}:/usr/share/hw-audio {BASE}/nxp:/odm/etc/audio/nxp {folder}/DMI:{dmi}',
        'BindPaths=/run/kirin-amp:/home/ubuntu/.config/pulse '
        '/run/user/1000/pulse:/run/user/1000/pulse /run/user/1000/bus:/run/user/1000/bus ' + ' '.join(binds),
        'Environment=HOME=/tmp XDG_CONFIG_HOME=/tmp/.config XDG_RUNTIME_DIR=/run/user/1000 '
        'PULSE_SERVER=unix:/run/user/1000/pulse/native DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus '
        f'LD_LIBRARY_PATH={BASE}', 'StandardOutput=null', 'StandardError=null'
    ]


def wait_for_speaker():
    # The login screen can still have the card open when the user's daemon starts.
    # Retry only the missing module, never replace another output or restart Pulse.
    loaded = False
    deadline = time.monotonic() + 23
    for step in range(15):
        if time.monotonic() >= deadline:
            break
        try:
            sinks = pulse('list', 'short', 'sinks')
            if SINK in sinks:
                if loaded:
                    pulse('set-sink-volume', SINK, '16384')
                return
            rows = [row.split() for row in sinks.splitlines() if row.strip()]
            if (not loaded and step in (3, 8, 12) and len(rows) == 1 and
                    rows[0][1:3] == ['auto_null', 'module-null-sink.c'] and
                    'module-alsa-card' not in pulse('list', 'short', 'modules') and
                    not pulse('list', 'short', 'sink-inputs').strip()):
                pulse('load-module', *CARD)
                loaded = True
        except sp.SubprocessError:
            pass
        time.sleep(1)
    raise RuntimeError('speaker output unavailable')


def main():
    validate()
    wait_for_speaker()
    with tempfile.TemporaryDirectory(dir='/dev', prefix='.kirin-sound-') as tmp:
        folder = Path(tmp)
        require(stat.S_IMODE(folder.stat().st_mode) == 0o700)
        cmd = ['/usr/bin/systemd-run', '--unit=kirin-amp.service', '--collect']
        for option in properties(folder):
            cmd += ['-p', option]
        sp.run(cmd + [str(BIN)], check=True, timeout=16, stdin=sp.DEVNULL)
    # The vendor process can raise the initial mixer volume. Limit it once.
    time.sleep(2)
    sp.run(['/usr/bin/systemctl', 'is-active', '--quiet', 'kirin-amp.service'], check=True, timeout=4)
    import re
    volumes = re.findall(r'([0-9]+)%', pulse('get-sink-volume', SINK))
    if any(int(v) > 40 for v in volumes):
        pulse('set-sink-volume', SINK, '40%')


if __name__ == '__main__':
    main()
