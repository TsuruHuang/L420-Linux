"""Local desktop controls and scratchpad. All mutable data lives in RAM."""
import hashlib
import os
from pathlib import Path
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

RUN = Path('/run/desk')
RADIO = Path('/run/kirin-radio')
INK, MUTED, GREEN, WHITE, BG = '#102d43', '#466278', '#08695f', '#ffffff', '#eef5f6'
FONT = 'WenQuanYi Micro Hei'


def label(parent, text, size=17, color=INK, bold=False, **kwargs):
    w = tk.Label(parent, text=text, bg=parent['bg'], fg=color, justify='left',
                 font=(FONT, -size, 'bold' if bold else 'normal'), **kwargs)
    w.pack(anchor='w', pady=5)
    return w


def button(parent, text, fn, bg=GREEN, fg=WHITE):
    return tk.Button(parent, text=text, command=fn, font=(FONT, -22, 'bold'), relief='flat',
                     cursor='hand2', padx=18, pady=10, borderwidth=0, bg=bg, fg=fg,
                     activebackground='#b3ece1', activeforeground=INK, highlightthickness=0)


def notes(root):
    root.title('记事本  /  RAM')
    root.geometry('1050x750+400+275')
    path = Path('/home/ubuntu/notes.txt')
    bar = tk.Frame(root, bg=BG, padx=24, pady=16)
    bar.pack(fill='x')
    status = label(bar, '临时笔记     仅在本次启动中保留', 22, INK, True)
    area = tk.Text(root, font=('DejaVu Sans Mono', -24), bg=WHITE, fg=INK, wrap='word',
                   undo=True, padx=26, pady=20, borderwidth=0)
    area.pack(fill='both', expand=True)

    def save(*_):
        tmp = path.with_suffix('.new')
        try:
            with tmp.open('x', encoding='utf8') as f:
                f.write(area.get('1.0', 'end-1c'))
            tmp.replace(path)
            area.edit_modified(False)
            status.config(text='已暂存到 ~/notes.txt     重启后清空')
        except OSError:
            status.config(text='写入失败，请检查临时文件和空间')

    def close():
        if not area.edit_modified() or messagebox.askyesno('记事本', '放弃未暂存的更改？'):
            root.destroy()

    button(bar, '暂存   Ctrl S', save).pack(side='right')
    if path.is_file() and not path.is_symlink() and path.stat().st_size < 1024*1024:
        area.insert('1.0', path.read_text(encoding='utf8', errors='replace'))
    area.edit_modified(False)
    root.bind('<Control-s>', save)
    root.protocol('WM_DELETE_WINDOW', close)
    area.focus_set()


def send(name, secret, replies):
    try:
        key = hashlib.pbkdf2_hmac('sha1', secret, name, 4096, 32).hex()
        del secret
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(155)
            sock.connect(str(RADIO))
            sock.sendall((name.hex()+' '+key+'\n').encode('ascii'))
            reply = sock.recv(256)
        if reply == b'Wi-Fi connected.\n':
            replies.put('已连接，已取得内网地址')
        elif reply.startswith(b'Wi-Fi link present'):
            replies.put('已连上无线，尚未取得匹配的内网地址')
        else:
            replies.put('连接未成功，请检查名称、密码和 WPA2 模式')
    except OSError:
        replies.put('服务未响应，请勿连续重试')


def controls(root):
    if os.ttyname(0) != '/dev/tty1':
        raise SystemExit('local console required')
    root.title('Kirin  /  Wi-Fi')
    root.geometry('650x850+1430+110')
    root.resizable(False, False)
    top = tk.Frame(root, bg=INK, padx=38, pady=23)
    top.pack(fill='x')
    label(top, 'K I R I N    /    U B U N T U    2 4 . 0 4', 19, '#84e7ce', True)
    label(top, '无线网络', 40, WHITE, True)
    body = tk.Frame(root, bg=WHITE, padx=38, pady=25)
    body.pack(fill='x')
    status = label(body, '正在准备内置无线网卡…', 22, GREEN, True, wraplength=570)
    fields = []
    for title, hidden in [('网络名称    WPA2 个人版', False), ('密码    仅本次连接使用', True)]:
        label(body, title, 20, MUTED)
        entry = tk.Entry(body, font=(FONT, -24), bg=BG, fg=INK, insertbackground=INK,
                         show='*' if hidden else '', exportselection=False,
                         relief='flat', highlightthickness=2, highlightcolor=GREEN, highlightbackground=BG)
        entry.pack(fill='x', ipady=9, pady=(0, 12))
        fields.append(entry)
    replies = queue.Queue()
    busy = False
    last = ''
    started = time.monotonic()

    def connect(*_):
        nonlocal busy, last
        if busy or not RADIO.is_socket():
            return
        name, secret = (f.get().encode('utf8') for f in fields)
        if not 1 <= len(name) <= 32 or not 8 <= len(secret) <= 63:
            last = '请检查网络名称和密码长度'
            return
        fields[1].delete(0, 'end')
        busy = True
        threading.Thread(target=send, args=(name, secret, replies), daemon=True).start()

    bar = tk.Frame(body, bg=WHITE)
    bar.pack(fill='x', pady=10)
    submit = button(bar, '连接 Wi-Fi', connect)
    submit.pack(side='left')
    button(bar, '暂时隐藏', root.withdraw, BG, INK).pack(side='right')
    foot = tk.Frame(root, bg=BG, padx=38, pady=20)
    foot.pack(fill='both', expand=True)
    label(foot, '临时桌面   /   文件随重启清空', 23, INK, True)
    label(foot, 'Ctrl Alt T   打开终端        Ctrl Alt N   记事本', 20, MUTED)
    timer = label(foot, '', 20, MUTED)
    root.protocol('WM_DELETE_WINDOW', root.withdraw)
    root.bind('<Return>', connect)
    fields[0].focus_set()

    def tick():
        nonlocal busy, last
        if not replies.empty():
            last = replies.get()
            busy = False
        ready = RADIO.is_socket()
        if busy:
            text = '正在连接，请稍候…'
        elif Path('/run/desktop-lan').exists():
            carrier = Path('/sys/class/net/wlan0/carrier')
            try:
                linked = carrier.read_text().strip() == '1'
            except OSError:
                linked = False
            text = '已连接，已取得内网地址' if linked else '无线连接已断开'
        elif ready:
            text = last or '内置 Wi-Fi 已就绪'
        elif last:
            text = last
        elif Path('/run/desktop-radio-failed').exists() or time.monotonic()-started > 50:
            text = '无线暂不可用，可以继续离线操作'
        else:
            text = '正在准备内置无线网卡…'
        status.config(text=text)
        submit.config(state='normal' if ready and not busy else 'disabled')
        minutes = max(0, 60-int((time.monotonic()-started)/60))
        timer.config(text=f'Ctrl Alt Q   返回文字        剩余约 {minutes} 分钟')
        for kind in ('open', 'leave'):
            try:
                (RUN/kind).unlink()
            except FileNotFoundError:
                continue
            root.deiconify()
            root.lift()
            fields[0].focus_force()
            if kind == 'leave' and messagebox.askyesno('返回文字界面',
                    '确认关闭所有图形窗口？\n未暂存的内容将丢失。电脑不会自动重启。', parent=root):
                root.destroy()
                return
        root.after(400, tick)

    tick()
    root.update()
    (RUN/'ready').touch()


if __name__ == '__main__':
    if os.getuid() != 1000 or os.geteuid() != 1000 or os.getgroups() or os.environ['DISPLAY'] != ':7':
        raise SystemExit('local desktop only')
    window = tk.Tk()
    window.config(bg=BG)
    window.option_add('*Dialog.msg.font', (FONT, -21))
    {'notes': notes, 'control': controls}[sys.argv[1]](window)
    window.mainloop()
