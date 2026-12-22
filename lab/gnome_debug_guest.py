"""Disposable guest-only loopback and one-use key. No host network or shared storage."""
import json
import socket


def check_gui(dev):
    pid = os.fork()
    if not pid:
        time.sleep(1)
        chars(dev, 'gui\n')
        os._exit(0)
    assert D['P']['console']() == 'gui'
    os.waitpid(pid, 0)
    print('GUI-REQUEST')


def setup_debug():
    assert os.listdir('/sys/class/net') == ['lo']
    sp.run(['ip', 'link', 'set', 'lo', 'up'], check=True)
    sp.run(['ssh-keygen','-q','-t','ed25519','-N','','-C','test','-f','/run/lab-client'], check=True)
    Path('/panel/debug.pub').write_bytes(b'from="127.0.0.1" '+Path('/run/lab-client.pub').read_bytes())
    Path('/etc/kirin/controller').write_text('127.0.0.1')
    broker = Path('/panel/desk_debug.py')
    code = broker.read_text()
    broker.write_text(code[:code.index('def address():')]+"def address():\n    return '127.0.0.1'\n\n"+
                      code[code.index('def terminal('):])


def check_policy():
    settings = sp.check_output(['/usr/sbin/sshd','-T','-f','/panel/gnome-sshd.conf',
                                '-o','ListenAddress=127.0.0.1'])
    for policy in [b'permitrootlogin no',b'passwordauthentication no',b'authenticationmethods publickey',
                   b'disableforwarding yes',b'permittty yes',b'forcecommand none']:
        assert policy in settings, policy


def check_debug(dev):
    def closed():
        with socket.socket() as s:
            return s.connect_ex(('127.0.0.1',2222)) != 0
    assert closed()
    print('SSH-OFF')
    chars(dev, 'debug\n')
    wait_file(Path('/run/gnome-sshd/host.pub'), 12)
    time.sleep(3)
    check_policy()
    Path('/run/lab-known').write_bytes(b'[127.0.0.1]:2222 '+Path('/run/gnome-sshd/host.pub').read_bytes())
    cmd = ['ssh','-F','none','-i','/run/lab-client','-o','StrictHostKeyChecking=yes',
           '-o','UserKnownHostsFile=/run/lab-known','-o','IdentitiesOnly=yes',
           '-o','BatchMode=yes','-o','ConnectTimeout=10','-p','2222','-T','ubuntu@127.0.0.1']
    sp.run(['ssh-keygen','-q','-t','ed25519','-N','','-C','unpaired','-f','/run/unpaired'], check=True)
    unpaired = sp.run(['/usr/bin/ssh' if part == 'ssh' else '/run/unpaired' if part == '/run/lab-client'
                        else part for part in cmd]+['false'], capture_output=True, timeout=20)
    assert unpaired.returncode == 255 and b'Permission denied' in unpaired.stderr
    print('UNPAIRED-DENIED')
    assert sp.check_output(cmd+['id -u'], timeout=18).strip() == b'1000'
    print('SSH-USER')
    Path('/run/test-send').write_bytes(b'roundtrip')
    sp.run(['sftp','-b','-',*cmd[1:-4],'-P','2222',cmd[-1]], input=(
           b'put /run/test-send /home/ubuntu/test-transfer\n'
           b'get /home/ubuntu/test-transfer /run/test-back\n'), timeout=25, check=True)
    assert Path('/run/test-back').read_bytes() == b'roundtrip'
    print('SSH-FILES')
    data = json.loads(sp.check_output(cmd+['python3 -ISB /panel/desk_report.py'], timeout=45))
    print('LAB-REPORT', data)
    assert data['glx'] == 'llvmpipe' and data['mode'][0] == '2160x1440'
    assert 'libLLVM' in data['shell_libs'] and len(data['cpu_pct']) == 6
    print('SSH-SAMPLE')
    chars(dev, '\n')
    time.sleep(4)
    assert closed()
    assert not Path('/run/gnome-debug-active').exists()
    print('SSH-CLOSED')
