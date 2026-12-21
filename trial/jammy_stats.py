"""A short, RAM-only summary. Never read arguments, environment, identifiers or logs."""
import os
from pathlib import Path
import time


def label(name):
    for known in ('gnome-shell', 'gnome-initial-s', 'Xorg', 'NetworkManager', 'systemd-network',
                  'systemd-udevd', 'systemd-journal', 'systemd', 'dbus-daemon', 'wifi',
                  'python3', 'tracker-miner-f', 'gnome-terminal-', 'wpa_supplicant',
                  'irq', 'kworker', 'ksoftirqd', 'rcu_sched', 'kswapd', 'gdm', 'pulseaudio'):
        if name.startswith(known):
            return known
    return 'other'


def wait_kind(task):
    try:
        channel = (task/'wchan').read_text().strip()
    except OSError:
        return 'unknown'
    for word in ('access_verify', 'fork', 'mutex', 'rtnl', 'wait_for_completion',
                 'io_schedule', 'page', 'flush', 'poll', 'futex', 'pipe', 'schedule'):
        if word in channel:
            return word
    return 'unknown'


def sample(proc):
    with (proc/'stat').open() as stat:
        counts = list(map(int, stat.readline().split()[1:9]))
    mem = {line.split(':')[0]: int(line.split()[1])//1024
           for line in (proc/'meminfo').read_text().splitlines() if line.endswith(' kB')}
    mem['oom'] = next((int(line.split()[1]) for line in (proc/'vmstat').read_text().splitlines()
                       if line.startswith('oom_kill ')), None)
    rows = {}
    blocked = []
    for task in proc.iterdir():
        if not task.name.isdecimal():
            continue
        try:
            head, tail = (task/'stat').read_bytes().rsplit(b') ', 1)
            fields = tail.split()
            name = label(head.partition(b'(')[2].decode('ascii', 'replace'))
            rows[task.name, fields[19]] = (name, int(fields[11])+int(fields[12]), int(fields[21]))
            if fields[0] == b'D':
                blocked.append(name+'/'+wait_kind(task))
        except (OSError, ValueError, IndexError):
            continue
    return sum(counts), counts[3], counts[4], mem, rows, blocked


def memory(snapshot, page_size):
    mem, tasks = snapshot[3:5]
    top = sorted(tasks.values(), key=lambda item: item[2], reverse=True)[:3]
    values = ' '.join(f'{key} {mem.get(key, "?")}' for key in
                      ('AnonPages','Shmem','SUnreclaim','Cached'))
    return (values+f'\n{len(tasks)} tasks  OOM {mem["oom"] if mem["oom"] is not None else "?"}  RSS '+
            ' '.join(f'{name} {pages*page_size//1048576}' for name, _, pages in top))


def report(previous, current):
    total, idle, wait, mem, tasks, blocked = current
    elapsed = max(1, total-previous[0])
    busy = elapsed-(idle-previous[1])-(wait-previous[2])
    cpu = {}
    for key, (name, ticks, _) in tasks.items():
        if key in previous[4]:
            cpu[name] = cpu.get(name, 0) + max(0, ticks-previous[4][key][1])
    top = sorted(cpu, key=cpu.get, reverse=True)[:3]
    return (f'CPU {busy/elapsed:.0%}  IO {(wait-previous[2])/elapsed:.0%}  available {mem["MemAvailable"]} MiB'
            f'  D {len(blocked)}\n' +
            '  '.join(f'{name} {cpu[name]/elapsed:.1%}' for name in top) +
            ('\nD: '+', '.join(blocked[:3]) if blocked else ''))


def main():
    proc = Path('/proc')
    if (os.getuid() != 0 or 'kirin_jammy_ram' not in (proc/'cmdline').read_text().split()
            or not Path('/run/initramfs/shutdown').is_file()
            or not any(x.split()[1:3] == ['/run', 'tmpfs']
                       for x in (proc/'mounts').read_text().splitlines())):
        raise SystemExit(1)
    folder = Path('/run/kirin-stats')
    previous = sample(proc)
    page_size = os.sysconf('SC_PAGE_SIZE')
    low = None
    history = []
    last = 'none sampled'
    while True:
        time.sleep(2)
        now = sample(proc)
        stamp = str(int(time.monotonic()))+'s'
        if now[-1]:
            last = stamp+' '+', '.join(now[-1][:3])
        history = (history+[stamp+' '+report(previous, now)])[-3:]
        if low is None or now[3]['MemAvailable'] < low:
            low = now[3]['MemAvailable']
            worst = f'Low at {stamp}: {low} MiB available\n'+memory(now, page_size)
        previous = now
        tmp = folder/'next'
        tmp.write_text('\n'.join(history)+'\n'+memory(now, page_size)+'\nLast D: '+last+'\n'+worst+'\n')
        tmp.replace(folder/'summary')


if __name__ == '__main__':
    main()
