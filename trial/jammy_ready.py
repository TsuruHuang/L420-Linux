"""Initialize the original client before GNOME. Credentials arrive only via the private socket."""
CONFIG = HERE/'radio.conf'
DIRECTORY = HERE/'control'
CONTROL = DIRECTORY/'wlan0'
EMPTY = b'ctrl_interface='+os.fsencode(DIRECTORY)+b'\n'


def command(request):
    path = HERE/'request'
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.bind(str(path))
        try:
            sock.sendto(request, str(CONTROL))
            reply, sender = sock.recvfrom(128)
            return reply.strip() if sender == str(CONTROL) else b''
        finally:
            path.unlink(missing_ok=True)


def prepare():
    global client, lease, startup
    startup = 'W1: Original Wi-Fi client unavailable.'
    status('W1')
    DIRECTORY.mkdir(mode=0o700)
    CONFIG.write_bytes(EMPTY)
    try:
        client = sp.Popen([WPA+'/wpa_supplicant','-Dnl80211','-iwlan0','-c',str(CONFIG)],
                          env=dict(os.environ,LD_LIBRARY_PATH=WPA,OPENSSL_CONF='/dev/null'),
                          stdin=NULL,stdout=NULL,stderr=NULL,start_new_session=True)
        startup = 'W3: Client did not create its interface before login.'
        for _ in range(100):
            if client.poll() is not None:
                startup = 'W2: Client stopped before login.'
                return
            if CONTROL.is_socket():
                break
            time.sleep(.1)
        else:
            return
        startup = 'W3: Client did not answer before login.'
        if command(b'PING') != b'PONG':
            return
        # Keep the same foreground, carrier-driven IPv4 client in RAM. A blank
        # WPA profile cannot join a network. Do not launch executables from GTK.
        startup = 'W5: Address service unavailable before login.'
        config = HERE/'wlan-dhcp.conf'
        config.write_text('clientid\nbroadcast\nnogateway\n')
        lease = sp.Popen(['/usr/sbin/dhcpcd','-4','-B','-L','--nodev','-t','0','-f',str(config),
                          '-c','/bin/true','wlan0'], stdin=NULL,stdout=NULL,stderr=NULL,
                         start_new_session=True)
        startup = None
    except OSError:
        pass
    finally:
        status(startup[:2] if startup else 'W9')


def connect(name, psk):
    if startup:
        return startup
    if client.poll() is not None:
        return 'W2: Client stopped after login.'
    if lease.poll() is not None:
        return 'W5: Address service stopped after login.'
    status('W3')
    try:
        if command(b'PING') != b'PONG':
            return 'W3: Client did not answer after login.'
    except OSError:
        return 'W3: Client interface unavailable after login.'
    online = False
    try:
        CONFIG.write_bytes(EMPTY+b'network={\nssid='+name+b'\nkey_mgmt=WPA-PSK\npsk='+psk+b'\n}\n')
        if command(b'RECONFIGURE') != b'OK':
            return 'W3: Wi-Fi configuration rejected.'
        CONFIG.write_bytes(EMPTY)
        failure = authenticated(client, CONTROL)
        if failure:
            return failure
        status('W6')
        for _ in range(55):
            if client.poll() is not None:
                return 'W2: Wi-Fi client stopped.'
            if lease.poll() is not None:
                return 'W5: Address service stopped.'
            if local_address():
                online = True
                return 'Wi-Fi connected.'
            time.sleep(1)
        return 'W6: Linked, no matching local network address.'
    except (ValueError, OSError) as exc:
        return 'W3: Wi-Fi request error '+str(getattr(exc,'errno',None) or 0)+'.'
    finally:
        CONFIG.write_bytes(EMPTY)
        if not online and client.poll() is None:
            try:
                if command(b'RECONFIGURE') != b'OK':
                    raise OSError('reset')
            except OSError:
                stop(client)
                raise
