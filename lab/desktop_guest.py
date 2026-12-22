"""QEMU-only integration driver. No network interface, fake radio socket data only."""
import hashlib
import signal

D = runpy.run_path('/panel/desktop.py')
RUN = Path('/run/desk')


def chars(dev, text):
    mapping = {}
    for offset, row in [(16, 'qwertyuiop'), (30, 'asdfghjkl'), (44, 'zxcvbnm')]:
        mapping.update({ch:offset+i for i,ch in enumerate(row)})
    mapping.update({' ':57, '\n':28, '\t':15})
    for ch in text:
        emit(dev, (1, mapping[ch], 1))
        emit(dev, (1, mapping[ch], 0))


def shortcut(dev, key):
    emit(dev, (1, 29, 1), (1, 56, 1))
    chars(dev, key)
    emit(dev, (1, 56, 0), (1, 29, 0))
    time.sleep(1)


def wait_file(path, limit=15):
    for _ in range(limit*10):
        if path.exists():
            return
        time.sleep(.1)
    raise RuntimeError('missing '+path.name)


def drive(dev, pad):
    wait_file(RUN/'ready', 55)
    time.sleep(5)
    # Pointer starts at screen centre inside the terminal. Focus by physical click.
    emit(pad, (1, 330, 1), (1, 325, 1), (3, 47, 0), (3, 57, 15),
         (3, 53, 400), (3, 54, 300), (3, 0, 400), (3, 1, 300))
    emit(pad, (1, 272, 1))
    emit(pad, (1, 272, 0))
    emit(pad, (1, 330, 0), (1, 325, 0), (3, 57, -1))
    time.sleep(.6)
    chars(dev, 'touch ready\n')
    time.sleep(.5)
    print('DESK-SCREEN')
    time.sleep(2)
    marker = Path('/home/ubuntu/ready')
    wait_file(marker, 5)
    assert marker.stat().st_uid == 1000
    marker.unlink()
    print('DESK-XTERM')
    shortcut(dev, 'n')
    time.sleep(1)
    chars(dev, 'memo')
    emit(dev, (1, 29, 1))
    chars(dev, 's')
    emit(dev, (1, 29, 0))
    notes = Path('/home/ubuntu/notes.txt')
    wait_file(notes, 4)
    assert notes.read_text() == 'memo'
    print('DESK-NOTES')
    shortcut(dev, 'w')
    chars(dev, 'lab\ttemporary\n')
    wait_file(Path('/run/lab-request'), 5)
    print('DESK-WIFI')
    shortcut(dev, 'q')
    time.sleep(1)
    chars(dev, '\n')


def mock_radio():
    # Exercise the same uid, tty1 and framing checks with synthetic data.
    stack = runpy.run_path('/panel/network.py')
    sandbox = Path('/run/fake')
    sandbox.mkdir()
    for n in ('plat', 'wifi'):
        (sandbox/n).write_text('running')

    def path(name):
        if name in ('/sys/hisys/boot', '/sys/class/net/wlan0'):
            return sandbox
        return Path(name)

    def receive(name, psk):
        assert name == b'lab'.hex().encode()
        assert psk == hashlib.pbkdf2_hmac('sha1', b'temporary', b'lab', 4096, 32).hex().encode()
        Path('/run/lab-request').touch()
        return 'Wi-Fi connected.'

    stack['radio'].__globals__.update(Path=path, quiet=lambda *a, **kw: None, connect=receive)
    stack['radio']()


def desktop_lab():
    import traceback
    assert os.getpid() == 1 and b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes()
    assert not [p for p in Path('/sys/block').iterdir() if p.name.startswith(('vd','sd','mmc','nvme'))]
    assert os.listdir('/sys/class/net') == ['lo']
    D['guard']()
    D['P']['check_mode']()
    keyboard, pad = device(False), device(True)
    D['init_ram']()
    def verbose_app(args, stdin=sp.DEVNULL):
        return sp.Popen(D['P']['CLIENT']+args, cwd=D['HOME'], env=D['ENV'], stdin=stdin,
                        stdout=sp.DEVNULL, start_new_session=True)
    D['display'].__globals__['app'] = verbose_app
    for path in ['/usr/bin/jwm', '/usr/bin/xterm', '/opt/kirin-wifi/wpa_supplicant']:
        env = dict(os.environ)
        if path.startswith('/opt/'):
            env['LD_LIBRARY_PATH'] = '/opt/kirin-wifi'
            version = sp.check_output([path, '-v'], env=env, stderr=sp.STDOUT)
            assert b'2.9' in version
        assert b'not found' not in sp.check_output(['ldd', path], env=env)
    assert Path('/vendor/firmware/hi1105/pilot/WL_ITCM.bin').is_file()
    print('DESK-VENDOR')
    pid = os.fork()
    if not pid:
        mock_radio()
        os._exit(0)
    tester = os.fork()
    if not tester:
        try:
            drive(keyboard, pad)
        except BaseException:
            traceback.print_exc()
            print('LAB-FAILED')
            os._exit(1)
        os._exit(0)
    D['display']()
    assert not Path('/tmp/.X11-unix/X7').exists() and not Path('/panel/server.auth').exists()
    assert not any(p.stat().st_uid == 1000 for p in Path('/proc').glob('[0-9]*'))
    test_console(D['P'], keyboard)
    print('DESK-CLOSED')
    # Abrupt manager startup failure must still restore the text console.
    (RUN/'ready').unlink(missing_ok=True)
    Path('/usr/bin/jwm').rename('/usr/bin/jwm-disabled')
    try:
        D['display']()
    except (FileNotFoundError, RuntimeError):
        assert not Path('/tmp/.X11-unix/X7').exists()
        test_console(D['P'], keyboard)
        print('DESK-FAIL-CLOSED')
    else:
        raise RuntimeError('missing WM accepted')
    print('DESK-PASS')


try:
    desktop_lab()
except BaseException:
    import traceback
    traceback.print_exc()
    print('LAB-FAILED')
time.sleep(20)
