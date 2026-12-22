"""Build the persistent desktop without changing the verified GNOME RAM archive."""
from trial import gnome_debug as debug
from scripts.boot_archive import members
from lab.build import check

HERE=debug.g.HERE


def controls(text):
    text=text[:text.index('def send(')]+(HERE/'station_radio.py').read_text(encoding='utf8')+'\n\n'+text[text.index('def controls('):]
    text=text.replace('650x930','680x1040').replace('+1430+110','+1410+80')
    text=text.replace('密码    仅本次连接使用','无线密码').replace('记事本  /  RAM','记事本  /  Ubuntu')
    text=text.replace('临时笔记     仅在本次启动中保留','个人笔记     保存在 ~/notes.txt')
    text=text.replace('已暂存到 ~/notes.txt     重启后清空','已保存到 ~/notes.txt').replace('暂存','保存')
    text=text.replace('临时桌面   /   文件随重启清空','Ubuntu 桌面   /   文件和软件会保留')
    text=text.replace("    bar = tk.Frame(body,", """    remember,clear=install_controls(root,body,lambda: busy)
    bar = tk.Frame(body,""")
    text=text.replace('args=(name, secret, replies)', 'args=(name,secret,replies,remember.get())')
    text=text.replace('        if busy:\n            text =',"""        online=Path('/run/desktop-lan').exists()
        clear.config(state='normal' if SAVED.exists() and not busy else 'disabled')
        ready=ready and not online
        if not busy and ready and AUTO.exists() and not last:
            busy=True
            threading.Thread(target=send,args=(None,None,replies),daemon=False).start()
        if busy:
            text =""")
    text=text[:text.index('        minutes =')]+"""        hint='已记住网络，登录后自动连接' if SAVED.exists() else '勾选后连接成功会替换已保存的网络'
        if Path('/run/gnome-debug-active').exists():
            hint='SSH 调试已开启，原终端回车可关闭'
        timer.config(text=hint)
"""+text[text.index("        for kind in ('open', 'leave'):"):]
    check('remember.get()' in text and 'install_controls(root,body,lambda' in text and
          '重启后清空' not in text and 'AUTO.exists()' in text,'controls hooks')
    return text


def support():
    layer=members(debug.addon())[1]
    files={k:val for k,(_,val) in layer.items() if k not in ('glxinfo','gnome-init','gui.rc')}
    for name in ['gnome.py','panel.py','gnome-sshd.conf']:
        files[name]=files[name].replace(b'/panel/auth',b'/run/desktop.auth')
    files['panel.py']=files['panel.py'].replace(b"ROOT/'auth'",b"Path('/run/desktop.auth')").replace(
        b"ROOT/'server.log'",b"Path('/run/desktop-X.log')").replace(b'RAM console.',b'Ubuntu console. Type gui to reopen GNOME.')
    files['gui.rc']=b"unset HISTFILE\ngui() { exit 42; }\n"
    files['panel.conf']=(HERE/'panel_kms.conf').read_bytes()
    files['network.py']=(HERE/'network.py').read_bytes()
    files['gnome_session.py']=debug.t.session()
    files['desk_terminal']=(HERE/'desk_terminal').read_bytes().replace(b' /  RAM',b' /  Desktop')
    files['desk_shell']=files['desk_shell'].replace(b'RAM desktop   |   Temporary files only',
        b'Persistent desktop   |   Files and installed packages survive restart')+b"""
apps() { python3 -ISB /panel/services.py "$@"; }
export PATH="$PATH:$HOME/kirin-tools-v1/bin:$HOME/kirin-tools-v1/codex-path"
echo '  apps list     offline Ubuntu packages'
echo '  deskexit      close desktop, then type exit for safe restart'
"""
    files['desk_app.py']=controls(files['desk_app.py'].decode()).encode()
    files['desk_debug.py']=files['desk_debug.py'].replace(b'kirin_gnome',b'kirin_station').replace(
        b"!= b'tmpfs'",b"!= b'ext4'")
    for key in ('vault','services','start'):
        files[key+'.py']=(HERE/('station_'+key+'.py')).read_bytes()
    g=files['gnome.py'].decode()
    g=g[:g.index('def guard():')]+g[g.index('def app('):g.index('def main():')]
    g=g.replace("ROOT/'server.auth'","Path('/run/server.auth')").replace(
        "    Path('/etc/machine-id').write_text", "    if not Path('/etc/machine-id').read_text().strip():\n        Path('/etc/machine-id').write_text")
    g=g[:g.index("            if Path('/run/gnome-debug-active')")]+g[g.index('            time.sleep(.25)',g.index('def run_desktop(')):]
    g=g.replace("GSETTINGS_BACKEND='memory'","GSETTINGS_BACKEND='keyfile'").replace('timeout=25','timeout=100')
    files['gnome.py']=g.encode()
    for name,data in files.items():
        if name.endswith('.py'):
            compile(data,name,'exec')
    return files
