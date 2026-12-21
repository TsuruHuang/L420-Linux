#!/usr/bin/python3 -IB
"""Per-user GNOME indicator for Kirin Wi-Fi. No radio commands or credentials."""
import ctypes as ct
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import unicodedata

APP = 'Kirin Wi-Fi'
MANAGER = '/usr/local/bin/wifi'
STATUS = '/run/kirin-nearby'
UNKNOWN = ('offline', '暂时无法读取 Wi-Fi 状态', '请稍后刷新')
METHODS = {'WPA2': 'WPA2', 'WPA3': 'WPA3', 'open': '开放网络',
           'OWE': '增强开放', 'enterprise': '企业网络', 'other': '其他认证'}


def network_name(raw):
    if not isinstance(raw, str) or not re.fullmatch(r'(?:[a-f0-9]{2}){1,32}', raw):
        raise ValueError('invalid network name')
    text = bytes.fromhex(raw).decode('utf8', errors='replace')
    text = ''.join('�' if unicodedata.category(c).startswith('C')
                   or c in '\u2028\u2029' else c for c in text)
    return text if text.strip() else '未命名网络'


def describe(info, default, dns):
    if not isinstance(info, dict) or type(info.get('bound')) is not bool:
        raise ValueError('invalid status')
    if info.get('active') == '':
        return 'offline', 'Wi-Fi 未连接', '打开管理窗口选择网络'
    name = network_name(info.get('active'))
    if not info['bound']:
        return 'acquiring', name, '正在获取网络地址…'
    method = METHODS.get(info.get('security'), 'Wi-Fi')
    if default and dns:
        return 'connected', '已连接 · ' + name, method + ' · 已配置网关和 DNS'
    detail = '仅局域网' if not default else '未配置 DNS'
    return 'no-route', '已连接 · ' + name, method + ' · ' + detail


def link_state():
    try:
        up = Path('/sys/class/net/wlan0/operstate').read_text().strip()
        rows = (line.split() for line in Path('/proc/net/route').read_text().splitlines())
        default = any(r[:2] == ['wlan0', '00000000'] and len(r) > 7
                      and r[7] == '00000000' and int(r[3], 16) & 1 for r in rows)
        return up, default
    except (ValueError, OSError):
        return '', False


def read_status():
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(4)
        sock.connect(STATUS)
        if struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != 0:
            raise PermissionError('unexpected helper')
        sock.sendall(b'status\n')
        with sock.makefile('rb') as stream:
            data = stream.readline(2048)
    if not data.endswith(b'\n'):
        raise ValueError('incomplete status')
    info = json.loads(data)
    _, default = link_state()
    dns = False
    if default:
        out = subprocess.check_output(['/usr/bin/resolvectl', 'dns', 'wlan0'], timeout=3,
                                      env={'LC_ALL': 'C'}, stderr=subprocess.DEVNULL)
        dns = bool(out.partition(b':')[2].strip())
    return describe(info, default, dns)


class Indicator:
    """Use Ubuntu's installed AppIndicator library without an extra GI package."""
    def __init__(self, menu):
        lib = ct.CDLL('libayatana-appindicator3.so.1')
        ptr, string = ct.c_void_p, ct.c_char_p

        def bind(name, result, *args):
            fn = getattr(lib, 'app_indicator_' + name)
            fn.argtypes, fn.restype = args, result
            return fn

        capsule = ct.pythonapi.PyCapsule_GetPointer
        capsule.argtypes, capsule.restype = [ct.py_object, string], ptr
        self.obj = bind('new', ptr, string, string, ct.c_int)(
            b'kirin-wifi', b'network-wireless-acquiring-symbolic', 0)
        if not self.obj:
            raise RuntimeError('indicator unavailable')
        self.icon = bind('set_icon_full', None, ptr, string, string)
        bind('set_title', None, ptr, string)(self.obj, APP.encode())
        bind('set_menu', None, ptr, ptr)(self.obj, capsule(menu.__gpointer__, None))
        bind('set_status', None, ptr, ct.c_int)(self.obj, 1)

    def update(self, state):
        self.icon(self.obj, ('network-wireless-' + state + '-symbolic').encode(), APP.encode())


class Panel:
    def __init__(self, app):
        self.menu = Gtk.Menu()
        self.name = self.item('正在读取 Wi-Fi…')
        self.detail = self.item('请稍候')
        self.menu.append(Gtk.SeparatorMenuItem())
        self.manage = self.item('管理 Wi-Fi…', self.open_manager)
        self.item('刷新连接状态', self.refresh)
        self.menu.append(Gtk.SeparatorMenuItem())
        self.item('本次登录隐藏图标', lambda *_: app.quit())
        self.menu.show_all()
        self.indicator = Indicator(self.menu)
        self.busy = False
        self.previous = None
        self.deadline = 0
        self.tick()
        GLib.timeout_add_seconds(4, self.tick)

    def item(self, text, callback=None):
        entry = Gtk.MenuItem(label=text, use_underline=False)
        if callback:
            entry.connect('activate', callback)
        else:
            entry.set_sensitive(False)
        self.menu.append(entry)
        return entry

    def open_manager(self, *_):
        def closed(child, res):
            child.wait_finish(res)
            self.manage.set_sensitive(True)
            self.manage.set_label('管理 Wi-Fi…')
            self.refresh()
        try:
            proc = Gio.Subprocess.new([MANAGER], Gio.SubprocessFlags.NONE)
        except GLib.Error:
            self.detail.set_label('打开失败，请从应用列表启动 Kirin Wi-Fi')
            return
        self.manage.set_sensitive(False)
        self.manage.set_label('管理窗口已打开')
        proc.wait_async(None, closed)

    def tick(self):
        # Local kernel files only. Keep the socket-activated helper idle between checks.
        current = link_state()
        if current != self.previous or time.monotonic() >= self.deadline:
            self.refresh()
        return True

    def refresh(self, *_):
        if self.busy:
            return
        self.busy = True
        self.previous = link_state()

        def worker():
            try:
                result = read_status()
            except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                result = UNKNOWN
            GLib.idle_add(self.show, result)
        threading.Thread(target=worker, daemon=True).start()

    def show(self, result):
        state, name, detail = result
        self.name.set_label(name)
        self.detail.set_label(detail)
        self.indicator.update(state)
        self.busy = False
        self.deadline = time.monotonic() + (10 if state == 'acquiring' or result == UNKNOWN else 60)
        return False


def native_menu_active(Gio, GLib, uuid='kirin-wifi@l420.local'):
    # Shell 42 discovers local extensions at login. Keep a standalone fallback
    # for sessions where the extension is missing, disabled or failed to load.
    interface = 'org.gnome.Shell.Extensions'
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(interface, '/org/gnome/Shell/Extensions', interface,
                               'GetExtensionInfo', GLib.Variant('(s)', (uuid,)), None,
                               Gio.DBusCallFlags.NONE, 3000, None)
        return result.unpack()[0].get('state') == 1
    except GLib.Error:
        return False


def main():
    if (os.getuid() != 1000 or 'kirin_partition' not in Path('/proc/cmdline').read_text().split()
            or Path('/etc/kirin/partition-v1').read_bytes() != b'jammy-independent-1\n'):
        return 1
    if sys.argv[1:] == ['--status']:
        try:
            result = read_status()
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            result = UNKNOWN
        print(json.dumps(result))
        return 0
    global Gtk, Gio, GLib
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, Gio, GLib
    if native_menu_active(Gio, GLib):
        return 0

    def activate(app):
        if not hasattr(app, 'panel'):
            app.hold()
            app.panel = Panel(app)
    app = Gtk.Application(application_id='org.kirin.WifiPanel')
    app.connect('activate', activate)
    return app.run(sys.argv)


if __name__ == '__main__':
    sys.exit(main())
