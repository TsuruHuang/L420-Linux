"""Jammy RAM radio protocol. Appended to the original vendor bootstrap."""
import errno
import fcntl


def local_address():
    """Read only this interface's IPv4 address and mask, without a netlink dump."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        def read(request):
            result = fcntl.ioctl(sock, request, struct.pack('256s', b'wlan0'))
            return socket.inet_ntoa(result[20:24])

        try:
            local = ipaddress.IPv4Interface(read(0x8915)+'/'+read(0x891b))
        except OSError as exc:
            if exc.errno == errno.EADDRNOTAVAIL:
                return False
            raise
    ctrl = ipaddress.IPv4Address(CLIENT.read_text().strip())
    return ctrl in local.network and any(local.network.subnet_of(ipaddress.ip_network(net))
                                         for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))


def authenticated(proc, control):
    """Ask the vendor client for its own state. No station queries or event logging."""
    path = HERE/'query'
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(1)
        sock.bind(str(path))
        responded = False
        try:
            deadline = time.monotonic()+40
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    return 'W2: Original Wi-Fi client stopped.'
                if control.is_socket():
                    try:
                        sock.sendto(b'STATUS', str(control))
                        data, sender = sock.recvfrom(4096)
                        if sender == str(control):
                            responded = True
                            if b'wpa_state=COMPLETED' in data.splitlines():
                                return None
                    except (FileNotFoundError, ConnectionRefusedError, socket.timeout):
                        pass
                time.sleep(.5)
        finally:
            path.unlink(missing_ok=True)
    if not responded:
        return 'W3: No response from original Wi-Fi client.'
    return 'W4: No authenticated link. Check network name and WPA2 settings.'


def stop(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=4)


def connect(name, psk):
    cfg = HERE/'radio.conf'
    control = HERE/'control'
    client = lease = None
    online = False
    stage = 'W1'
    try:
        status(stage)
        control.mkdir(mode=0o700, exist_ok=True)
        cfg.write_bytes(b'ctrl_interface='+os.fsencode(control)+b'\nnetwork={\nssid='+name+
                        b'\nkey_mgmt=WPA-PSK\npsk='+psk+b'\n}\n')
        client = sp.Popen([WPA+'/wpa_supplicant','-Dnl80211','-iwlan0','-c',str(cfg)],
                          env=dict(os.environ,LD_LIBRARY_PATH=WPA,OPENSSL_CONF='/dev/null'),
                          stdin=NULL,stdout=NULL,stderr=NULL,start_new_session=True)
        stage = 'W3'
        status(stage)
        failure = authenticated(client, control/'wlan0')
        if failure:
            return failure
        cfg.unlink()
        stage = 'W5'
        status(stage)
        config = HERE/'wlan-dhcp.conf'
        config.write_text('clientid\nbroadcast\nnogateway\n')
        lease = sp.Popen(['/usr/sbin/dhcpcd','-4','-B','-L','--nodev','-t','55','-f',str(config),
                          '-c','/bin/true','wlan0'], stdin=NULL,stdout=NULL,stderr=NULL,
                         start_new_session=True)
        stage = 'W6'
        status(stage)
        for _ in range(60):
            time.sleep(1)
            if client.poll() is not None:
                return 'W2: Original Wi-Fi client stopped.'
            if lease.poll() is not None:
                return 'W5: Linked, address service stopped.'
            if local_address():
                online = True
                return 'Wi-Fi connected.'
        return 'W6: Linked, no matching local network address.'
    except (OSError, ValueError, sp.SubprocessError) as exc:
        return stage+': Radio error '+str(getattr(exc,'errno',None) or 0)+'.'
    finally:
        cfg.unlink(missing_ok=True)
        if not online:
            try:
                stop(lease)
            finally:
                stop(client)


def accept_requests(server):
    connected = False
    unavailable = False
    while True:
        peer, _ = server.accept()
        with peer:
            _, uid, _ = struct.unpack('3i', peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != 1000:
                continue
            peer.settimeout(5)
            try:
                packet = peer.makefile('rb').readline(150)
                if not re.fullmatch(rb'(?:[0-9a-f]{2}){1,32} [0-9a-f]{64}\n',packet):
                    continue
                if unavailable:
                    result = 'W7: Previous client did not close.'
                elif connected:
                    result = 'Wi-Fi connected.' if local_address() else 'W6: Local address lost.'
                else:
                    try:
                        result = connect(*packet.strip().split())
                    except (OSError, sp.SubprocessError):
                        unavailable = True
                        result = 'W7: Could not close radio client.'
                    connected = result == 'Wi-Fi connected.'
                    status('W8' if connected else result[:2])
                peer.sendall((result+'\n').encode('ascii'))
            except OSError:
                # A window may be closed while the radio is working.
                continue
