"""Small fixed read-only display report. No filenames, addresses, keys or window contents."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import time


def cpu():
    result = {}
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            name = (proc/'comm').read_text().strip()
            if name not in ('gnome-shell','Xorg'):
                continue
            fields = (proc/'stat').read_text().split()
            result[name] = int(fields[13])+int(fields[14])
        except (OSError, ValueError, IndexError):
            continue
    return result


def main():
    if os.getuid() != 1000 or 'kirin_gnome' not in Path('/proc/cmdline').read_text().split():
        raise SystemExit(1)
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', XAUTHORITY='/panel/auth', DISPLAY=':7',
               LIBGL_ALWAYS_SOFTWARE='1', GALLIUM_DRIVER='llvmpipe', LP_NUM_THREADS='3')
    report = {}
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if proc.stat().st_uid != 1000 or (proc/'comm').read_text().strip() != 'gnome-shell':
                continue
            mapped = (proc/'maps').read_text(errors='replace')
            report['shell_libs'] = [s for s in ('libLLVM','libgallium','libmutter','libmali') if s in mapped]
            break
        except OSError:
            continue
    for cmd, field in [(['/usr/bin/xrandr','--current'], 'mode'), (['/panel/glxinfo','-B'], 'glx')]:
        try:
            output = sp.check_output(cmd, timeout=12, env=env, stderr=sp.DEVNULL).decode(errors='replace')
        except (OSError, sp.SubprocessError):
            report[field] = 'unavailable'
            continue
        if field == 'mode':
            match = re.search(r'^\s+(\d+x\d+)\s+.*?\b(\d+\.\d+)\*', output, re.M)
            report[field] = list(match.groups()) if match else 'unknown'
        else:
            line = next((s.lower() for s in output.splitlines() if 'OpenGL renderer string:' in s), '')
            report[field] = next((s for s in ('llvmpipe','mali','softpipe') if s in line), 'unknown')
    report['cores'] = os.cpu_count()
    report['cpu_pct'] = []
    for _ in range(6):
        t, initial = time.monotonic(), cpu()
        time.sleep(1)
        final = cpu()
        scale = 100/os.sysconf('SC_CLK_TCK')/(time.monotonic()-t)
        report['cpu_pct'].append({name:round((final[name]-initial[name])*scale,1)
                                  for name in initial.keys() & final.keys()})
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
