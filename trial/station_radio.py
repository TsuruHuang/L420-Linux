"""Spliced into the local GNOME controls. WPA2 only, optional single saved network."""
import runpy
service = runpy.run_path('/panel/services.py')
request = service['request']
SAVED, AUTO = service['SAVED'], service['AUTO']


def send(name, secret, replies, remember=False):
    try:
        if name is None:
            packet = request(b'auto')
            if not service_packet(packet):
                replies.put('无法自动连接，可以手动输入网络名称和密码')
                return
        else:
            key = hashlib.pbkdf2_hmac('sha1',secret,name,4096,32)
            del secret
            packet = name.hex().encode()+b' '+key.hex().encode()
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(150)
            sock.connect(str(RADIO))
            sock.sendall(packet+b'\n')
            reply = sock.makefile('rb').readline(256)
        if reply == b'Wi-Fi connected.\n':
            result = request(b'connected '+(packet if remember else b''))
            replies.put('已连接' if result==b'OK' else '已连接，保存设置时出错')
        else:
            replies.put('没有连接成功，请核对网络名称和密码')
    except OSError:
        replies.put('无线服务暂时不可用，请检查后再试')


def service_packet(packet):
    import re
    return re.fullmatch(rb'(?:[a-f0-9]{2}){1,32} [a-f0-9]{64}',packet)


def install_controls(root, body, busy):
    remember=tk.BooleanVar(value=True)
    row=tk.Frame(body,bg=WHITE)
    row.pack(fill='x',pady=2)
    tk.Checkbutton(row,text='记住此网络，登录后自动连接',variable=remember,
                   font=(FONT,-20),bg=WHITE,fg=INK,activebackground=WHITE).pack(side='left')

    def forget():
        if busy() or not SAVED.exists():
            return
        if messagebox.askyesno('忘记网络','删除保存的网络？当前连接会保留到本次退出。',parent=root):
            try:
                if request(b'forget')!=b'OK':
                    raise OSError
                remember.set(False)
            except OSError:
                messagebox.showerror('忘记网络','未能删除保存的网络。',parent=root)

    clear=button(row,'忘记网络',forget,BG,INK)
    clear.pack(side='right')
    return remember,clear
