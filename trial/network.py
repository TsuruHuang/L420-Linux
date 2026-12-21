"""Local network helper for the confirmed RAM terminal. No external services or downloads."""
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess as sp
import threading
import time

HERE = Path('/run/kirin-ssh')
CLIENT = Path('/etc/kirin/controller')
IP = '/usr/bin/ip'
CONF = '/etc/kirin/ssh-local.conf'
RADIO = Path('/run/kirin-radio')
WPA = '/opt/kirin-wifi'
NULL = sp.DEVNULL
KEY_LOCK = threading.Lock()


def quiet(args, timeout=12):
    return sp.run(args,stdin=NULL,capture_output=True,timeout=timeout,check=True).stdout


def info(msg):
    print('KIRIN NET - '+msg,flush=True)


def status(line):
    with Path('/run/radio-status').open('a') as out:
        print(line,file=out)


def address(nic):
    ctrl = ipaddress.IPv4Address(CLIENT.read_text().strip())
    private = ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')
    if not any(ctrl in ipaddress.ip_network(n) for n in private):
        return
    entries = json.loads(quiet([IP,'-j','-4','addr','show','dev',nic]))
    for entry in entries:
        for val in entry.get('addr_info',[]):
            local = ipaddress.IPv4Interface(val['local']+'/'+str(val['prefixlen']))
            if ctrl in local.network and any(local.ip in ipaddress.ip_network(n) for n in private):
                return str(local.ip)


def serve(nic):
    addr = address(nic)
    if not addr:
        info('No matching local IPv4 address.')
        return False
    key = HERE/'host'
    with KEY_LOCK:
        if not key.exists():
            quiet(['ssh-keygen','-q','-t','ed25519','-N','','-C','kirin','-f',str(key)],35)
    args = ['/usr/sbin/sshd','-f',CONF,'-o','ListenAddress='+addr,
            '-o','PidFile='+str(HERE/(nic+'.pid'))]
    quiet(args+['-t'])
    proc = sp.Popen(args+['-D','-e'],stdin=NULL,stdout=NULL,stderr=NULL,start_new_session=True)
    time.sleep(.5)
    if proc.poll() is not None:
        info('SSH did not start.')
        return False
    digest = quiet(['ssh-keygen','-lf',str(key)+'.pub']).decode().split()[1]
    line = 'SSH '+addr+'  2222  '+digest
    (Path('/run')/('kirin-'+nic+'.txt')).write_text(line+'\n')
    print('\n'+line+'\n', flush=True)
    return True


def wired(nic, attempts=91):
    """Wait for the existing DHCP client, without holding up the local Wi-Fi prompt."""
    for attempt in range(attempts):
        if attempt:
            time.sleep(1)
        if (Path('/sys/class/net')/nic/'device/driver').resolve().name != 'r8152':
            return
        try:
            if address(nic):
                serve(nic)
                return
        except (ValueError, OSError, sp.SubprocessError):
            continue
    info('Wired login unavailable. Local terminal stays active.')


def radio():
    folder = Path('/sys/hisys/boot')
    status('Vendor platform check')
    for name in ('plat','wifi'):
        node = folder/name
        if not node.is_file():
            status(name+' missing')
            return
        if node.read_text().strip() != 'running':
            node.write_text('init\n')
        active = node.read_text().strip() == 'running'
        status(name+(' running' if active else ' not running'))
        if not active:
            return
    for _ in range(15):
        if Path('/sys/class/net/wlan0').exists():
            break
        time.sleep(1)
    else:
        status('wlan0 absent')
        return
    status('wlan0 present')
    quiet([IP,'link','set','dev','wlan0','up'],30)
    status('wlan0 up')
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(RADIO))
        os.chown(RADIO,0,1000)
        os.chmod(RADIO,0o660)
        server.listen(1)
        status('Local wifi command ready')
        while True:
            client,_ = server.accept()
            with client:
                pid,uid,_ = struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                if uid!=1000 or not Path(f'/proc/{pid}/fd/0').exists() or os.readlink(f'/proc/{pid}/fd/0')!='/dev/tty1':
                    continue
                client.settimeout(5)
                try:
                    data = client.makefile('rb').readline(150)
                    if not re.fullmatch(rb'(?:[0-9a-f]{2}){1,32} [0-9a-f]{64}\n', data):
                        continue
                    name, psk = data.strip().split()
                    result = connect(name,psk)
                    status(result)
                    client.sendall((result+'\n').encode('ascii'))
                    if result in ('Wi-Fi connected.','Wi-Fi online but SSH did not start.'):
                        RADIO.unlink(missing_ok=True)
                        return
                except (OSError,sp.SubprocessError):
                    status('connection attempt failed')


def request_address():
    """Report only milestones, never log SSIDs, hardware identifiers or addresses."""
    config=HERE/'wlan-dhcp.conf'
    config.write_text('clientid\nbroadcast\noption domain_name_servers\noption routers\n')
    args=['/usr/sbin/dhcpcd','-4','-B','-L','--nodev','-t','65','-f',str(config),
          '-c','/usr/local/sbin/kirin-dns','wlan0']
    child=sp.Popen(args,stdin=NULL,stdout=NULL,stderr=sp.PIPE,start_new_session=True)
    def report():
        for line in child.stderr:
            for marker,code in ((b'soliciting','DHCP requesting'),(b'offered','DHCP offer received'),
                                (b'leased','DHCP lease received'),(b'carrier lost','Wireless link lost'),
                                (b'timed out','DHCP timed out'),(b'already running','DHCP already running')):
                if marker in line:
                    status(code)
                    break
    threading.Thread(target=report).start()
    for _ in range(70):
        time.sleep(1)
        if address('wlan0'):
            return True
        if child.poll() is not None:
            status('DHCP client stopped: '+str(child.returncode))
            break
    if child.poll() is None:
        child.terminate()
        child.wait(timeout=5)
    return False


def connect(name,psk):
    cfg = HERE/'radio.conf'
    proc = None
    good = False
    try:
        cfg.write_bytes(b'network={\nssid='+name+b'\nkey_mgmt=WPA-PSK\npsk='+psk+b'\n}\n')
        status('Starting UOS Wi-Fi client')
        proc=sp.Popen([WPA+'/wpa_supplicant','-Dnl80211','-iwlan0','-c',str(cfg)],
                      env=dict(os.environ,LD_LIBRARY_PATH=WPA,OPENSSL_CONF='/dev/null'),
                      stdin=NULL,stdout=NULL,stderr=NULL,start_new_session=True)
        for _ in range(30):
            time.sleep(1)
            if proc.poll() is not None:
                return 'Wireless service stopped.'
            if Path('/sys/class/net/wlan0/carrier').read_text().strip()=='1':
                break
        else:
            return 'No Wi-Fi link. Check the network name, WPA2 mode and password.'
        status('Wireless link established. Requesting IPv4')
        if request_address():
            good=True
            if not serve('wlan0'):
                return 'Wi-Fi online but SSH did not start.'
            return 'Wi-Fi connected.'
        return 'Wi-Fi link present, no matching LAN address.'
    finally:
        cfg.unlink(missing_ok=True)
        if proc and not good and proc.poll() is None:
            proc.terminate()


def main():
    if os.geteuid()!=0 or 'kirin_remote' not in Path('/proc/cmdline').read_text().split():
        return
    if quiet(['findmnt','-nro','FSTYPE','/']).strip()!=b'tmpfs':
        return
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
    HERE.mkdir(mode=0o700)
    Path('/run/sshd').mkdir(mode=0o755,exist_ok=True)
    Path('/dev/pts').mkdir(exist_ok=True)
    if not os.path.ismount('/dev/pts'):
        quiet(['mount','-t','devpts','devpts','/dev/pts','-o','gid=5,mode=620'])
    selected = Path('/run/kirin-ethernet')
    if selected.is_file():
        nic = selected.read_text().strip()
        if re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}',nic):
            threading.Thread(target=wired, args=(nic,)).start()
    try:
        radio()
    except (OSError,sp.SubprocessError) as e:
        with Path('/run/radio-status').open('a') as f:
            print('wireless error',type(e).__name__,getattr(e,'errno',None),file=f)
    finally:
        info('For wireless status: cat /run/radio-status')


if __name__=='__main__':
    main()
