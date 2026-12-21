"""Keep early vendor authentication. Request a LAN lease only after COMPLETED."""
from hashlib import sha256
from pathlib import Path
from trial import jammy_ready_build as previous
from trial.system_build import replace

FLAGS, pack = previous.FLAGS, previous.pack

REQUEST = b"""        status('W6')
        if RESULT.exists() or WANT.exists():
            return 'W5: Previous address request is closing.'
        WANT.touch(exist_ok=False)
        try:
            errors = {
                'timeout':'W6: No DHCP reply. Try again.',
                'mismatch':'W6: Lease outside the local network or invalid.',
                'stopped':'W5: Address client stopped.',
                'error':'W5: Could not apply local address.',
            }
            for _ in range(44):
                if client.poll() is not None:
                    return 'W2: Wi-Fi client stopped.'
                try:
                    state = RESULT.read_text()
                except FileNotFoundError:
                    state = ''
                if state in errors:
                    return errors[state]
                if state == 'bound' and local_address():
                    online = True
                    return 'Wi-Fi connected.'
                time.sleep(1)
            if state == 'waiting':
                return 'W6: Still waiting for DHCP.'
            if state == 'bound':
                return 'W6: Lease received but address check failed.'
            return 'W5: Address worker did not respond.'
        finally:
            if not online:
                WANT.unlink(missing_ok=True)
"""


def parts(cfg,base):
    entry, files = previous.parts(cfg,base)
    entry = replace(entry,b'    trap - EXIT',
                    b'    /bin/busybox cp /bin/busybox /newroot/payload/usr/local/lib/kirin/busybox\n    trap - EXIT')
    src = files['radio.py'][1]
    src = replace(src,b'global client, lease, startup',b'global client, startup')
    src = replace(src,src[src.index(b'        # Keep the same foreground'):src.index(b'        startup = None')],b'')
    src = replace(src,b'def connect(name, psk):',
                  b"WANT = HERE/'address-wanted'\nRESULT = HERE/'address-result'\n\n\ndef connect(name, psk):")
    src = replace(src,b"    if lease.poll() is not None:\n        return 'W5: Address service stopped after login.'\n",b'')
    src = replace(src,src[src.index(b"        status('W6')"):src.index(b'    except (ValueError, OSError) as exc:')],REQUEST)
    compile(src,'lease-radio','exec')
    files['radio.py'] = (0o600,src)
    hook = Path(__file__).with_name('jammy_lease.py').read_bytes().replace(b'\r\n',b'\n')
    compile(hook,'lease','exec')
    files['payload/usr/local/lib/kirin/lease'] = (0o755,hook)
    # RAM preview only. Leave the vendor watchdog untouched by Jammy's
    # reboot phase. Retain the native service stop, sync and unmount path.
    files['payload/etc/systemd/system.conf.d/90-kirin-ram.conf'] = (
        0o644,b'[Manager]\nRebootWatchdogSec=0\n')
    files['payload/usr/lib/systemd/system-shutdown/kirin-stage'] = (0o755,b"""#!/bin/sh
case "$1" in
    reboot|poweroff) echo "KIRIN - Late shutdown reached: $1" >/dev/console ;;
esac
""")
    system = 'payload/etc/systemd/system/'
    files[system+'multi-user.target.d/lease.conf'] = (0o644,b'[Unit]\nWants=kirin-lease.path\n')
    files[system+'kirin-lease.path'] = (0o644,b"""[Unit]
ConditionKernelCommandLine=kirin_jammy_ram
[Path]
PathExists=/run/initramfs/run/kirin-ssh/address-wanted
""")
    files[system+'kirin-lease.service'] = (0o644,b"""[Unit]
ConditionKernelCommandLine=kirin_jammy_ram
[Service]
ExecStart=/usr/local/lib/kirin/lease
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=CAP_NET_RAW CAP_NET_ADMIN CAP_NET_BIND_SERVICE
StandardOutput=null
StandardError=null
""")
    return entry,files


def signature(cfg, base):
    public = dict(cfg, data='', swap='', anchor=0, disk='', parts=[])
    return sha256(FLAGS.encode()+pack(*parts(public, base))).hexdigest()
