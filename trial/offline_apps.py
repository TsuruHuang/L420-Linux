"""User-level front end for the existing station catalog. No privileged GUI."""
from pathlib import Path
import os
import runpy
import subprocess as sp
import sys
import threading

ITEMS = {
    'gnome-clocks': ('时钟', '闹钟、世界时钟、秒表和计时器', 'org.gnome.clocks'),
    'eog': ('图片查看器', '浏览照片和矢量图标', 'org.gnome.eog'),
    'gnome-characters': ('字符表', '查找和复制符号与特殊字符', 'org.gnome.Characters'),
    'zip': ('ZIP 压缩', '在终端用 zip 创建压缩包', 'package-x-generic-symbolic'),
    'unzip': ('ZIP 解压', '在终端用 unzip 提取文件', 'package-x-generic-symbolic'),
    'htop': ('进程查看器', '在终端用 htop 查看资源占用', 'utilities-system-monitor-symbolic'),
    'tree': ('目录树', '在终端用 tree 查看文件夹结构', 'folder-symbolic'),
    'jq': ('JSON 工具', '在终端用 jq 查询和整理数据', 'text-x-generic-symbolic'),
}


def installed():
    p = sp.run(['dpkg-query', '-W', '-f=${Package} ${db:Status-Status}\\n', *ITEMS],
               stdout=sp.PIPE, stderr=sp.DEVNULL, text=True, timeout=10)
    if p.returncode not in (0, 1):
        raise RuntimeError('dpkg query')
    return {k for k in ITEMS if k+' installed' in p.stdout.splitlines()}


def main():
    if (os.getuid() != 1000 or 'kirin_station' not in Path('/proc/cmdline').read_text().split()
            or not Path('/etc/kirin/workstation-v1').is_file()
            or set(runpy.run_path('/panel/services.py')['CATALOG']) != set(ITEMS)):
        raise SystemExit('GNOME Desktop required')
    sys.path.append('/usr/lib/python3/dist-packages')
    import gi
    gi.require_version('Gtk', '4.0')
    from gi.repository import GLib, Gtk
    app = Gtk.Application(application_id='local.kirin.Offline')
    buttons = {}
    busy = False

    def activate(app):
        if app.get_active_window():
            app.get_active_window().present()
            return
        win = Gtk.ApplicationWindow(application=app, title='离线软件')
        win.set_default_size(660, 740)
        win.connect('close-request', lambda *_: busy)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      margin_top=20, margin_bottom=18, margin_start=24, margin_end=24)
        win.set_child(box)
        label = Gtk.Label(label='Ubuntu 24.04  ·  本机软件包', xalign=0)
        label.add_css_class('title-2')
        box.append(label)
        hint = Gtk.Label(label='安装后可在下次开机继续使用。安装期间请保持接电。', xalign=0, wrap=True)
        box.append(hint)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class('boxed-list')
        scroll.set_child(rows)
        box.append(scroll)
        status = Gtk.Label(xalign=0, wrap=True)
        box.append(status)

        def refresh(done=None, success=True):
            nonlocal busy
            busy = False
            try:
                have = installed()
            except Exception:
                status.set_text('无法读取安装状态，请关闭后重试。')
                for b in buttons.values():
                    b.set_sensitive(False)
                return False
            for k,b in buttons.items():
                b.set_label('已安装' if k in have else '安装')
                b.set_sensitive(k not in have)
                if k in have:
                    b.remove_css_class('suggested-action')
            status.set_text('已安装 %d 个，共 %d 个' % (len(have),len(ITEMS)) if done is None
                            else ('已安装 '+ITEMS[done][0] if success and done in have else '安装未完成，请检查软件包状态。'))
            return False

        def install(_, name):
            nonlocal busy
            if busy or name not in ITEMS:
                return
            busy = True
            for b in buttons.values():
                b.set_sensitive(False)
            status.set_text('正在安装'+ITEMS[name][0]+'，请勿退出桌面。')

            def run():
                success = False
                try:
                    sp.run(['/usr/bin/python3','-ISB','/panel/services.py','install',name],
                           stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True)
                    success = True
                except (OSError, sp.CalledProcessError):
                    pass
                finally:
                    GLib.idle_add(refresh,name,success)

            threading.Thread(target=run).start()

        for key,(title,desc,icon) in ITEMS.items():
            row = Gtk.Box(spacing=16, margin_top=11, margin_bottom=11, margin_start=12, margin_end=12)
            row.append(Gtk.Image(icon_name=icon, pixel_size=34))
            copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=3)
            heading = Gtk.Label(label=title,xalign=0)
            heading.add_css_class('heading')
            copy.append(heading)
            info = Gtk.Label(label=desc,xalign=0,wrap=True)
            info.add_css_class('dim-label')
            copy.append(info)
            row.append(copy)
            button = Gtk.Button(valign=Gtk.Align.CENTER,width_request=100)
            button.add_css_class('suggested-action')
            button.connect('clicked',install,key)
            buttons[key]=button
            row.append(button)
            rows.append(row)
        refresh()
        win.present()
        if sys.argv[1:]==['--check']:
            def check():
                print('offline-window',win.get_mapped(),len(buttons),len(installed()),flush=True)
                win.close()
                return False
            GLib.timeout_add(3000,check)

    app.connect('activate',activate)
    return app.run([sys.argv[0]])


if __name__ == '__main__':
    sys.exit(main())
