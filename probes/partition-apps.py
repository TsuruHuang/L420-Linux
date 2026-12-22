"""Exercise only new app instances. Do not capture window text or the desktop."""
from pathlib import Path
import os
import re
import signal
import subprocess as sp
import tempfile
import time


def run(*cmd,env):
    return sp.check_output(cmd,env=env,timeout=8,stderr=sp.DEVNULL).decode().strip()


def visible(group,env):
    ids=run('xprop','-root','_NET_CLIENT_LIST',env=env)
    for window in re.findall('0x[0-9a-fA-F]+',ids):
        try:
            prop=run('xprop','-id',window,'_NET_WM_PID',env=env)
            pid=int(prop.split(' = ')[1])
            if os.getpgid(pid)!=group:
                continue
            text=run('xwininfo','-id',window,env=env)
            if 'Map State: IsViewable' in text and all(int(re.search(k+r': (\d+)',text)[1])>100
                                                        for k in ('Width','Height')):
                return True
        except (OSError,sp.SubprocessError,IndexError,ValueError,TypeError):
            continue
    return False


def launch(exe,extra,env):
    # Use the desktop portal on the existing bus. Keep files and process groups separate.
    p=sp.Popen(['/usr/bin/'+exe,*extra],env=env,cwd=env['HOME'],
               start_new_session=True,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:
        end=time.monotonic()+13
        while time.monotonic()<end and p.poll() is None:
            time.sleep(.4)
            if visible(p.pid,env):
                time.sleep(2)
                return p.poll() is None and visible(p.pid,env)
        return False
    finally:
        if p.poll() is None:
            try:
                os.killpg(p.pid,signal.SIGTERM)
                p.wait(timeout=4)
            except ProcessLookupError:
                pass
            except sp.TimeoutExpired:
                os.killpg(p.pid,signal.SIGKILL)
                p.wait(timeout=3)


def test():
    if os.getuid()!=1000 or 'kirin_partition' not in Path('/proc/cmdline').read_text().split():
        raise SystemExit('Independent desktop only')
    runtime=Path('/run/user/1000')
    if runtime.stat().st_uid!=os.getuid():
        raise SystemExit('session')
    with tempfile.TemporaryDirectory(dir=runtime,prefix='app-test-') as tmp:
        folder=Path(tmp)
        env=dict(DBUS_SESSION_BUS_ADDRESS='unix:path='+str(runtime/'bus'),
                 HOME=tmp,PATH='/usr/bin:/bin',LANG='C.UTF-8',XDG_RUNTIME_DIR=str(runtime),
                 XDG_CONFIG_HOME=str(folder/'config'),XDG_CACHE_HOME=str(folder/'cache'),
                 XDG_DATA_HOME=str(folder/'data'),GSETTINGS_BACKEND='memory',GDK_BACKEND='x11',
                 LIBGL_ALWAYS_SOFTWARE='1',GALLIUM_DRIVER='llvmpipe',LP_NUM_THREADS='3',
                 XAUTHORITY=str(runtime/'gdm/Xauthority'),NO_AT_BRIDGE='1')
        settings=run('systemctl','--user','show-environment',env=env)
        env['DISPLAY']=re.search(r'^DISPLAY=(:[0-9]+)$',settings,re.M)[1]
        db=str(folder/'demo.db')
        run('sqlite3',db,'create table numbers(x); insert into numbers values(19),(23);',env=env)
        if run('sqlite3',db,'select sum(x) from numbers; pragma integrity_check;',env=env)!='42\nok':
            raise SystemExit('database')
        print('SQLite reopen and integrity OK',flush=True)
        sample=folder/'kirin-demo.py'
        sample.write_text('print(6 * 7)\n')
        failures=[]
        for exe,args in [('gtk3-demo',[]),('geany',['-i',str(sample)]),('drawing',[]),('gnome-clocks',[])]:
            if exe=='gtk3-demo' and not Path('/usr/bin/gtk3-demo').exists():
                print('gtk3-demo absent, skipped',flush=True)
                continue
            if sp.run(['pgrep','-u',str(os.getuid()),'-x',exe],env=env,
                      stdout=sp.DEVNULL,timeout=3).returncode!=1:
                print(exe,'already running or unable to check, skipped',flush=True)
                failures.append(exe)
                continue
            ok=launch(exe,args,env)
            print(exe,'visible' if ok else 'not verified',flush=True)
            if not ok:
                failures.append(exe)
        if failures:
            raise SystemExit(1)


if __name__=='__main__':
    test()
