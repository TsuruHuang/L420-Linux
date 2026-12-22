"""Appended to the enrolled system helpers in the supervised boot profile."""


def launch(tty):
    # Only this session pivots. PID 1, kernel workers and their root stay in RAM.
    pid=os.fork()
    if pid==0:
        try:
            require(ctypes.CDLL(None).unshare(0x00020000)==0,'mount namespace')
            cmd('mount','--make-rprivate','/')
            bind_session()
            enter(tty)
        except BaseException as e:
            report('KIRIN SESSION STOP',e)
            os._exit(1)
        os._exit(0)
    while True:
        child,status=os.waitpid(-1,0)
        if child==pid:
            return status


def shutdown():
    while True:
        try:
            drain()
            require(not active and cmd('findmnt','-nro','FSTYPE','/')=='tmpfs','supervisor moved')
            close()
            return
        except Exception as exc:
            report('Shutdown paused. Retrying safe unmount.',exc)
            if isinstance(exc,subprocess.CalledProcessError) and exc.cmd[0]=='umount':
                reason=exc.stderr.lower()
                print('Unmount reason:',next((s for s in ('busy','permission denied','not mounted')
                                             if s.encode() in reason),'unknown'),flush=True)
            time.sleep(5)


if __name__=='__main__':
    require(os.getpid()==1 and os.getuid()==0,'PID 1 only')
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    try:
        tty=sys.argv[1]
        require(tty in ('tty1','ttyAMA0'),'tty')
        print('KIRIN INPUT - ENTER within 90 seconds for supervised System.',flush=True)
        with open('/dev/'+tty,'rb',buffering=0) as console:
            require(select.select([console],[],[],90)[0] and console.readline(16)==b'\n','input timeout')
        prepare()
        print('KIRIN SYSTEM - Supervisor in RAM. System and home on disk.',flush=True)
        require(launch(tty)==0,'session exit')
    except Exception as e:
        report('KIRIN STOP:',e)
    if volume.writable or S['HOLDER'].is_mount():
        shutdown()
    time.sleep(6)
    ctypes.CDLL(None).reboot(0x01234567)
    while True:
        time.sleep(60)
