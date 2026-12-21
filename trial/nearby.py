"""Private, socket-activated bridge to Independent's existing vendor process."""
import json
import os
from pathlib import Path
import re
import socket
import struct
import time

STATE = Path('/run/initramfs/run/kirin-ssh')
CONTROL = STATE/'control/wlan0'
WANT = STATE/'address-wanted'
RESULT = STATE/'address-result'
HEX = rb'(?:[0-9a-f]{2}){1,32}'


def request(command):
    # Linux autobind lets the other mount namespace reply without shared files.
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.bind('')
        sock.connect(str(CONTROL))
        sock.send(command)
        return sock.recv(65536).rstrip(b'\n')


def unescape(data):
    escapes = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'e': b'\x1b',
               b'\\': b'\\', b'"': b'"'}
    def decode(m):
        value = m[1]
        return escapes[value] if value in escapes else bytes.fromhex(value[1:].decode())
    return re.sub(rb'\\(x[\da-fA-F]{2}|[nrte\\"])', decode, data)


def protection(flags):
    blocks = re.findall(rb'\[([^]]+)\]', flags)
    if any(f.startswith((b'WPA2-OWE-', b'RSN-OWE-')) for f in blocks):
        return 'OWE'
    if any(b'PSK' in f and f.startswith((b'WPA2-', b'RSN-')) for f in blocks):
        return 'WPA2/WPA3' if b'SAE' in flags else 'WPA2'
    if b'SAE' in flags:
        return 'WPA3'
    if any(f.startswith((b'WPA2-EAP-', b'RSN-EAP-')) for f in blocks):
        return 'enterprise'
    if b'ESS' in blocks and all(f in (b'ESS', b'WPS', b'UTF-8', b'WPS-PBC', b'WPS-PIN') for f in blocks):
        return 'open'
    return 'other'


def networks(data):
    best = {}
    for line in data.split(b'\n')[1:]:
        fields = line.split(b'\t', 4)
        if len(fields) != 5 or not re.fullmatch(rb'-?\d{1,3}', fields[2]):
            continue
        _, freq, level, flags, text = fields
        ssid = unescape(text)
        if not 1 <= len(ssid) <= 32 or not ssid.strip(b'\0') or not re.fullmatch(rb'\d{4,5}', freq):
            continue
        dbm = int(level)
        if not -127 <= dbm < 0:
            dbm = -128
        key = (ssid.hex(), protection(flags))
        band = '2.4' if int(freq) < 3000 else '5' if int(freq) < 5925 else '6'
        signal, bands = best.setdefault(key, (-128, set()))
        bands.add(band)
        best[key] = max(signal, dbm), bands
    return sorted([[name, kind, n, ' / '.join(sorted(bands))]
                   for (name, kind), (n, bands) in best.items()], key=lambda row: -row[2])


def association():
    info = dict(line.split(b'=', 1) for line in request(b'STATUS').split(b'\n') if b'=' in line)
    if b'wpa_state' not in info:
        raise OSError('status')
    if info[b'wpa_state'] != b'COMPLETED':
        return None, '', ''
    name = unescape(info.get(b'ssid', b''))
    index = info.get(b'id', b'')
    if not re.fullmatch(rb'\d{1,8}', index) or not 1 <= len(name) <= 32:
        raise OSError('association')
    method = info.get(b'key_mgmt', b'')
    kind = {b'NONE':'open', b'OWE':'OWE', b'SAE':'WPA3', b'FT-SAE':'WPA3',
            b'WPA2-PSK':'WPA2', b'WPA2-EAP':'enterprise'}.get(method, 'other')
    return index, name.hex(), kind


def current():
    return association()[:2]


def bound():
    try:
        return WANT.exists() and RESULT.read_bytes() == b'bound'
    except FileNotFoundError:
        return False


def wait(test, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(.4)
    return False


def renew():
    # Let the original guarded lease worker remove the old address and exit.
    WANT.unlink(missing_ok=True)
    if not wait(lambda: not RESULT.exists(), 10):
        return False
    WANT.touch(exist_ok=False)
    def done():
        try:
            return RESULT.read_bytes() in (b'bound', b'timeout', b'stopped', b'mismatch', b'error')
        except FileNotFoundError:
            return False
    return wait(done, 40) and bound()


def ok(command):
    if request(command) != b'OK':
        raise OSError('rejected')


def enterprise_ca():
    # Only the system trust store, in the vendor process's private RAM root.
    source = Path('/etc/ssl/certs/ca-certificates.crt')
    if source.stat().st_uid or source.stat().st_mode & 0o022 or not 0 < source.stat().st_size < 2**20:
        raise OSError('untrusted CA store')
    target = STATE/'nearby-roots.pem'
    tmp = STATE/'nearby-roots.tmp'
    with tmp.open('xb') as out:
        out.write(source.read_bytes())
    tmp.replace(target)


def settings(method, args):
    if method == b'psk' and re.fullmatch(rb'[0-9a-f]{64}', args):
        return [b'key_mgmt WPA-PSK', b'proto RSN', b'psk '+args]
    if method == b'open' and not args:
        return [b'key_mgmt NONE', b'auth_alg OPEN']
    if method == b'owe' and not args:
        return [b'key_mgmt OWE', b'proto RSN', b'ieee80211w 2', b'owe_only 1']
    if method == b'sae' and re.fullmatch(rb'(?:[0-9a-f]{2}){1,128}', args) and b'\0' not in bytes.fromhex(args.decode()):
        return [b'key_mgmt SAE', b'proto RSN', b'ieee80211w 2', b'sae_password '+args]
    if method == b'peap':
        domain, user, password = args.split(b' ')
        if (len(domain) <= 253 and b'.' in domain and
                all(re.fullmatch(rb'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part)
                    for part in domain.split(b'.')) and
                all(re.fullmatch(rb'(?:[0-9a-f]{2}){1,128}', v) for v in (user, password))):
            return [b'key_mgmt WPA-EAP', b'proto RSN', b'eap PEAP', b'phase2 "auth=MSCHAPV2"',
                    b'ca_cert "/run/kirin-ssh/nearby-roots.pem"', b'domain_match "'+domain+b'"',
                    b'identity '+user, b'password '+password]
    raise ValueError('invalid profile')


def stage(name, key, method=b'psk'):
    if not re.fullmatch(HEX, name):
        raise ValueError('invalid name')
    fields = settings(method, key)
    if method == b'peap':
        enterprise_ca()
    idx = request(b'ADD_NETWORK')
    if not re.fullmatch(rb'\d{1,8}', idx):
        raise OSError('add')
    try:
        for field in [b'ssid '+name, *fields]:
            ok(b'SET_NETWORK '+idx+b' '+field)
    except OSError:
        request(b'REMOVE_NETWORK '+idx)
        raise
    return idx


def switch(expected, target, key, method=b'psk'):
    previous, old = current()
    if (old != expected.decode() or old == target.decode() or
            (previous is not None and not bound()) or (previous is None and WANT.exists())):
        return 'changed'
    try:
        candidate = stage(target, key, method)
    except OSError:
        return 'unsupported'
    lease_changed = False
    try:
        ok(b'SELECT_NETWORK '+candidate)
        if not wait(lambda: current() == (candidate, target.decode()), 35):
            raise OSError('association')
        lease_changed = True
        if not renew() or current() != (candidate, target.decode()):
            raise OSError('lease')
    except OSError:
        try:
            if previous is None:
                if lease_changed:
                    WANT.unlink(missing_ok=True)
                    wait(lambda: not RESULT.exists(), 10)
                ok(b'REMOVE_NETWORK '+candidate)
                return 'W6' if lease_changed else 'W4'
            ok(b'SELECT_NETWORK '+previous)
            request(b'REMOVE_NETWORK '+candidate)
            linked = wait(lambda: current() == (previous, old), 35)
            if linked and (renew() if lease_changed or not bound() else bound()):
                return 'restored'
        except OSError:
            pass
        return 'lost'
    if previous is not None:
        request(b'REMOVE_NETWORK '+previous)
    return 'connected'


def handle(line):
    global last_scan
    if line in (b'list', b'scan', b'status'):
        fresh = False
        if line == b'scan' and time.monotonic() - last_scan >= 6:
            last_scan = time.monotonic()
            if request(b'SCAN') == b'OK':
                time.sleep(4)
                fresh = True
        rows = networks(request(b'SCAN_RESULTS')) if line != b'status' else []
        _, active, security = association()
        return dict(active=active, security=security, bound=bound(), rows=rows, fresh=fresh)
    match = re.fullmatch(rb'join (-|'+HEX+rb') ('+HEX+rb') (open|owe|sae|peap|psk)(?: ([a-z0-9 .-]+))?', line)
    if match:
        old, target, mode, args = match.groups()
        return dict(result=switch(b'' if old == b'-' else old, target, args or b'', mode))
    match = re.fullmatch(rb'switch ('+HEX+rb') ('+HEX+rb') ([0-9a-f]{64})', line)
    if match:
        return dict(result=switch(*match.groups()))
    raise ValueError('invalid operation')


last_scan = -10


def serve():
    if (os.getuid() or os.getenv('LISTEN_PID') != str(os.getpid()) or os.getenv('LISTEN_FDS') != '1'
            or 'kirin_partition' not in Path('/proc/cmdline').read_text().split()
            or Path('/etc/kirin/partition-v1').read_bytes() != b'jammy-independent-1\n'):
        raise SystemExit(1)
    with socket.socket(fileno=3) as listener:
        listener.settimeout(20)
        while True:
            try:
                peer, _ = listener.accept()
            except socket.timeout:
                return
            with peer:
                if struct.unpack('3i', peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != 1000:
                    continue
                peer.settimeout(2)
                try:
                    with peer.makefile('rb') as stream:
                        line = stream.readline(1024)
                    if not line.endswith(b'\n'):
                        continue
                    reply = handle(line[:-1])
                    peer.sendall(json.dumps(reply).encode()+b'\n')
                except (OSError, ValueError):
                    continue


if __name__ == '__main__':
    serve()
