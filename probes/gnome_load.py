"""Bounded desktop vs console benchmark for the already running L420 station."""
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
from time import monotonic as now, sleep

SECONDS = 2.4
PERIOD = .020
ORDERS = ((0, 1), (1, 0), (0, 1))
SCENES = ('still', 'scroll', 'move')
SOURCE = ''.join(f'def check_{i}(rows):\n    return [x * 3 for x in rows if x % 7 == {i%7}]\n'
                 for i in range(32))


def percentile(values, p):
    return sorted(values)[math.ceil(len(values)*p)-1]


def processes():
    found = {}
    for d in Path('/proc').glob('[0-9]*'):
        try:
            name = (d/'comm').read_text().strip()
            if name in ('gnome-shell', 'Xorg'):
                state = (d/'stat').read_text().rsplit(')', 1)[1].split()
                if state[0] != 'Z':
                    found[name] = d
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return found


def snapshot(procs):
    with open('/proc/stat') as f:
        ticks = list(map(int, f.readline().split()[1:9]))
    jobs = {}
    for name, d in procs.items():
        state = (d/'stat').read_text().rsplit(')', 1)[1].split()
        jobs[name] = int(state[11]) + int(state[12])
    return now(), ticks, jobs


def delta(a, b, hz):
    elapsed = b[0]-a[0]
    ticks = [y-x for x,y in zip(a[1], b[1])]
    busy = 100*(1-(ticks[3]+ticks[4])/sum(ticks))
    return dict(seconds=round(elapsed,3), busy=round(busy,2),
                **{name:round((b[2][name]-n)*100/hz/elapsed,2) for name,n in a[2].items()})


def memory(procs):
    mem = {l.split(':')[0]:int(l.split()[1]) for l in Path('/proc/meminfo').read_text().splitlines()
           if l.startswith(('MemTotal:', 'MemAvailable:'))}
    for name,d in procs.items():
        try:
            data = (d/'smaps_rollup').read_text().splitlines()
            mem[name] = next(int(l.split()[1]) for l in data if l.startswith('Pss:'))
        except (PermissionError, FileNotFoundError, StopIteration):
            pass
    return mem


def temperature():
    temps = [int(p.read_text()) for p in SENSORS]
    t = max(temps)
    if not 1 <= t < 80:
        raise RuntimeError('thermal guard: '+str(t))
    return t


def pause_until(deadline):
    delay = deadline-now()
    if delay > 0:
        sleep(delay)


def worker(start, timer):
    end = start+SECONDS
    if timer:
        delays = []
        for i in range(int(SECONDS/PERIOD)):
            target = start+i*PERIOD
            pause_until(target)
            delays.append(1000*(now()-target))
        return [round(percentile(delays,p),3) for p in (.50,.95,.99,1)]
    while now() < start:
        compile(SOURCE,'<synthetic>','exec',dont_inherit=True)
    count = 0
    while now() < end:
        compile(SOURCE,'<synthetic>','exec',dont_inherit=True)
        count += 1
    return count


def start_job(start, timer):
    # Tk can start additional threads. Use a fresh interpreter for each worker.
    command = ('import runpy,sys,signal,json; signal.alarm(10); '
               'work=runpy.run_path(sys.argv[1])["worker"]; '
               'print(json.dumps(work(float(sys.argv[2]),sys.argv[3]=="timer")))')
    return subprocess.Popen([sys.executable,'-ISB','-c',command,__file__,str(start),
                             'timer' if timer else 'build'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE)


def collect(job):
    data,_ = job.communicate(timeout=5)
    if job.returncode or not data:
        raise RuntimeError('worker interrupted')
    return json.loads(data)


def sample(scene, jobs, procs, ui):
    if jobs:
        for _ in range(8):
            if temperature() < 52:
                break
            sleep(.5)
    t0 = temperature()
    if ui:
        root, output = ui
        if not root.winfo_viewable():
            raise RuntimeError('test window hidden')
        root.geometry('+620+385')
        root.title(f'Kirin   /   {scene}   /   {jobs} workers')
        root.update()
    start = now()+.45
    peak = t0
    next_temp = start
    timer = start_job(start,True)
    pool = [start_job(start,False) for _ in range(jobs)]
    dt = 1/(60 if scene=='move' else 10)
    target = now()
    before = None
    changes = 0
    while now() < start+SECONDS:
        current = now()
        if before is None and current >= start:
            before = snapshot(procs)
        if current >= next_temp:
            try:
                peak = max(peak,temperature())
            except RuntimeError:
                for job in [timer,*pool]:
                    job.terminate()
                    job.wait()
                raise
            next_temp = current+.4
        if current >= target:
            if scene=='move':
                x = round(620+450*math.sin((current-start)*math.pi))
                root.geometry(f'+{x}+385')
            elif scene=='scroll':
                output.delete('1.0','2.0')
                output.insert('end',f'  {int(current*10)%10000:04d}    Checking local sources    ·    OK\n')
            if ui:
                root.update()
            changes += int(before is not None)
            target = max(current, target+dt)
        pause_until(min(target, start if before is None else start+SECONDS))
    after = snapshot(procs)
    counts = [collect(j) for j in pool]
    latency = collect(timer)
    if processes() != procs or min(counts,default=1) <= 0:
        raise RuntimeError('unexpected session state')
    return dict(scene=scene, workers=jobs, temp=max(peak,temperature()), wake_ms=latency,
                rate=round(sum(counts)/SECONDS,1), requests=changes if scene in ('move','scroll') else 0,
                **delta(before,after,os.sysconf('SC_CLK_TCK')))


def window():
    import tkinter as tk
    root = tk.Tk()
    root.geometry('800x560+620+385')
    output = tk.Text(root, bg='#15253c', fg='#a0f1dc', highlightthickness=0, bd=0,
                     padx=20, pady=24, font=('monospace',-19), cursor='arrow')
    output.pack(fill='both', expand=True)
    output.insert('end','  0000    Checking local sources    ·    OK\n'*20)
    root.update()
    return root,output


def main(mode):
    global SENSORS
    procs = processes()
    console = mode=='console'
    if not (os.getuid()==1000 and 'kirin_station' in Path('/proc/cmdline').read_text().split()
            and Path('/etc/kirin/workstation-v1').is_file() and len(os.sched_getaffinity(0))==8
            and ((console and not procs and os.ttyname(0)=='/dev/tty1') or
                 (mode in ('0','1','2') and set(procs)=={'gnome-shell','Xorg'}
                  and os.getenv('DISPLAY')==':7'))):
        raise SystemExit('unexpected environment')
    SENSORS = [p/'temp' for p in Path('/sys/class/thermal').glob('thermal_zone*')
               if (p/'type').read_text().strip() in ('cluster0','cluster1','cluster2')]
    signal.alarm(80)
    if console:
        print('Kirin CPU test - about 35 seconds. Keep power connected.',flush=True)
        sleep(2)
    result = dict(memory=memory(procs), rows=[])
    a = snapshot(procs)
    sleep(6)
    result['idle'] = delta(a,snapshot(procs),os.sysconf('SC_CLK_TCK'))
    ui = None if console else window()
    try:
        for i in (range(3) if console else [int(mode)]):
            for jobs in ORDERS[i]:
                for scene in (('console',) if console else SCENES[i:]+SCENES[:i]):
                    try:
                        result['rows'].append(sample(scene,jobs,procs,ui))
                    except RuntimeError as exc:
                        result['stop'] = [scene,jobs,str(exc)]
                        break
                    if jobs:
                        sleep(4)
                if 'stop' in result:
                    break
            if 'stop' in result:
                break
    finally:
        if ui:
            ui[0].destroy()
    result['after'] = memory(procs)
    if console:
        with Path(__file__).with_name('console.json').open('x') as f:
            json.dump(result,f)
        print(result.get('stop','PASS'), '- returning to the desktop.',flush=True)
    else:
        print(json.dumps(result),flush=True)


if __name__=='__main__':
    main(sys.argv[1])
