"""Move only this temporary test window. No screen capture or input collection."""
import json
import math
import os
from pathlib import Path
import runpy
import time
import tkinter as tk


def main():
    if (os.getuid() != 1000 or os.environ.get('DISPLAY') != ':7' or
            'kirin_gnome' not in Path('/proc/cmdline').read_text().split()):
        raise SystemExit('GNOME RAM only')
    cpu = runpy.run_path('/panel/desk_report.py')['cpu']
    root = tk.Tk()
    root.title('Kirin   /   Motion test   /   6 s')
    root.geometry('800x560+620+395')
    canvas = tk.Canvas(root, width=800, height=560, bg='#142333', highlightthickness=0)
    canvas.pack()
    for x in (40, 90, 140, 660, 710, 760):
        canvas.create_line(x, 0, x, 560, width=10, fill='#70eed1')
    canvas.create_text(400,250,text='窗口移动测试', font=('WenQuanYi Micro Hei', -44), fill='white')
    canvas.create_text(400,328,text='6 秒后自动关闭', font=('WenQuanYi Micro Hei', -26), fill='#70eed1')
    root.update()
    time.sleep(1)
    rows = []
    start = time.monotonic()
    last, initial, count = start, cpu(), 0
    try:
        while time.monotonic()-start < 6.05:
            now = time.monotonic()
            x = round(620+450*math.sin((now-start)*math.pi))
            root.geometry(f'+{x}+395')
            root.update()
            count += 1
            if now-last >= 1:
                current = cpu()
                scale = 100/os.sysconf('SC_CLK_TCK')/(now-last)
                rows.append({n:round((current[n]-initial[n])*scale,1) for n in initial.keys() & current.keys()})
                initial, last = current, now
            time.sleep(max(0, 1/60-(time.monotonic()-now)))
    finally:
        root.destroy()
    print(json.dumps(dict(move_requests=count, cpu_pct=rows)))


if __name__ == '__main__':
    main()
