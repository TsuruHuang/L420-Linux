"""Two automatic sessions on RAM copies, with a cold radio and with a preloaded radio."""
import subprocess

results=[]


def preload():
    if spec['disk']=='vda':
        require(b'linux,dummy-virt' in Path('/proc/device-tree/compatible').read_bytes(),'fixture')
        return 'SIM'
    require(spec['disk']=='sdd' and not holder.is_mount(),'target')
    require(cmd('findmnt','-nro','FSTYPE','/')=='tmpfs' and not root.is_mount(),'RAM first')
    for name in ('plat','wifi'):
        node=Path('/sys/hisys/boot')/name
        if node.read_text().strip()!='running':
            node.write_text('init\n')
        require(node.read_text().strip()=='running','radio '+name)
    for _ in range(15):
        if Path('/sys/class/net/wlan0').is_dir():
            break
        time.sleep(1)
    cmd('/usr/bin/ip','link','set','dev','wlan0','up')
    return 'UP'


def owners(loop):
    dev=os.stat(loop).st_rdev
    count=0
    for proc in Path('/proc').glob('[0-9]*'):
        for name in ('cwd','root','exe'):
            try:
                if (proc/name).stat().st_dev==dev:
                    count+=1
                    break
            except OSError:
                pass
    return count


def run_case(tty,case):
    print('KIRIN CHECK',case,'starting',flush=True)
    a=attach('home',home)
    b=attach('system',root)
    require(home.stat().st_uid==1000 and root.stat().st_uid==0 and not root.stat().st_mode & 0o022,'owners')
    pid=os.fork()
    if pid==0:
        try:
            os.environ['KIRIN_CASE']=case
            session(tty,b,a)
            if case=='B' and spec['disk']=='sdd':
                require(Path('/run/kirin-radio').is_socket(),'wireless helper')
        except BaseException as e:
            v2['report']('KIRIN CHECK session',e)
            os._exit(1)
        os._exit(0)
    while True:
        child,status=os.waitpid(-1,0)
        if child==pid:
            break
    v2['drain']()
    require(cmd('findmnt','-nro','FSTYPE','/')=='tmpfs','supervisor moved')
    count=owners(b)
    try:
        release(root,b)
        release(home,a)
    except Exception as e:
        results.append(case+' FAIL '+str(e)[:60]+' holders='+str(count))
        raise
    for name in ('system','home'):
        check_copy(name)
    require(status==0,'session failed')
    results.append(case+' PASS')
    print('KIRIN CHECK',results[-1],flush=True)


def main(tty):
    require(tty in ('tty1','ttyAMA0') and 'kirin_system' in Path('/proc/cmdline').read_text().split() and
            cmd('findmnt','-nro','FSTYPE','/')=='tmpfs' and
            not any(line.startswith('/dev/') for line in Path('/proc/mounts').read_text().splitlines()),
            'dedicated boot only')
    print('KIRIN INPUT - ENTER within 90 seconds for automatic RAM checks.',flush=True)
    with open('/dev/'+tty,'rb',buffering=0) as console:
        require(select.select([console],[],[],90)[0] and console.readline(16)==b'\n','input timeout')
    cmd('mount','--make-rprivate','/')
    root.mkdir(mode=0o700)
    copy_to_ram()
    require(not Path('/sys/class/net/wlan0').exists(),'radio already up')
    run_case(tty,'A')
    results.append('Radio '+preload())
    run_case(tty,'B')


if __name__=='__main__':
    if os.getpid()!=1 or os.getuid()!=0:
        raise SystemExit('PID 1 only')
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    try:
        main(sys.argv[1])
    except Exception as exc:
        v2['report']('KIRIN CHECK stopped',exc)
        if not results or 'FAIL' not in results[-1]:
            reason=exc.cmd[0] if isinstance(exc,subprocess.CalledProcessError) else str(exc)
            results.append('STOP '+str(reason)[:60])
    print('KIRIN RESULT - '+' / '.join(results),flush=True)
    print('Temporary test. Returning to UOS automatically.',flush=True)
    time.sleep(5 if spec['disk']=='vda' else 45)
    libc.reboot(0x01234567)
    while True:
        time.sleep(60)
