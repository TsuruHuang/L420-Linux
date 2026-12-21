"""Recheck the live vendor client on every request, even after a slow boot."""
client = None


def probe(ticks):
    if client is None:
        return 'W1: Original Wi-Fi client unavailable.'
    for tick in range(ticks+1):
        if client.poll() is not None:
            return 'W2: Original Wi-Fi client exited.'
        if CONTROL.is_socket():
            try:
                if command(b'PING') == b'PONG':
                    return None
            except OSError:
                pass
            return 'W3: Original client control did not answer.'
        if tick < ticks:
            time.sleep(.1)
    return 'W3: Original client control still missing.'


def launch():
    global client
    if client is not None and client.poll() is None:
        raise RuntimeError('already running')
    client = None
    if CONTROL.is_socket():
        CONTROL.unlink()
    CONFIG.write_bytes(EMPTY)
    try:
        client = sp.Popen([WPA+'/wpa_supplicant','-Dnl80211','-iwlan0','-c',str(CONFIG)],
                          env=dict(os.environ,LD_LIBRARY_PATH=WPA,OPENSSL_CONF='/dev/null'),
                          stdin=NULL,stdout=NULL,stderr=NULL,start_new_session=True)
    except OSError:
        pass


def prepare():
    DIRECTORY.mkdir(mode=0o700)
    status('W1')
    launch()
    problem = probe(100)
    status(problem[:2] if problem else 'W9')


def ensure_client():
    status('W3')
    problem = probe(20)
    if not problem:
        return None
    try:
        stop(client)
    except (OSError, sp.TimeoutExpired):
        return 'W3: Original client still busy. No duplicate started.'
    launch()
    return probe(120)
