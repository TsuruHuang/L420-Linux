#!/usr/bin/python3 -IB
"""Kirin Wi-Fi for the Independent GNOME desktop."""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import sys
import threading
import time
import unicodedata

RADIO = '/run/kirin-radio'
NEARBY = '/run/kirin-nearby'
PROFILE = r'(?:[0-9a-f]{2}){1,32} [0-9a-f]{64}'
KINDS = {'open': '开放网络', 'OWE': '增强开放 (OWE)', 'other': '其他加密',
         'enterprise': '企业网络 (PEAP)', 'WPA3': 'WPA3 个人', 'WPA2': 'WPA2 个人'}
SUPPORTED = ('WPA2', 'WPA2/WPA3', 'WPA3', 'OWE', 'open', 'enterprise')
EXTENDED = r'(?:[0-9a-f]{2}){1,32} (?:open|owe|sae (?:[0-9a-f]{2}){1,128}|peap [a-z0-9.-]{3,253} (?:[a-f0-9]{2}){1,128} (?:[a-f0-9]{2}){1,128})'


def profile(ssid, kind, key=b'', username=b'', domain=''):
    if not 1 <= len(ssid) <= 32:
        raise ValueError('网络名需 1–32 字节。')
    prefix = ssid.hex()+' '
    if kind in ('open', 'OWE'):
        return prefix+kind.lower()
    if kind == 'WPA2':
        if not 8 <= len(key) <= 63:
            raise ValueError('WPA2 密码需 8–63 字节。')
        return prefix+hashlib.pbkdf2_hmac('sha1', key, ssid, 4096, 32).hex()
    if not 1 <= len(key) <= 128:
        raise ValueError('请输入密码，最多 128 字节。')
    if kind == 'WPA3':
        return prefix+'sae '+key.hex()
    if kind == 'enterprise':
        domain = domain.strip().lower()
        if not 1 <= len(username) <= 128:
            raise ValueError('请输入用户名，最多 128 字节。')
        if (len(domain) > 253 or '.' not in domain or
                not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', s)
                        for s in domain.split('.'))):
            raise ValueError('请输入管理员提供的认证服务器完整域名。')
        return prefix+'peap '+domain+' '+username.hex()+' '+key.hex()
    raise ValueError('不支持该认证方式。')


def title(name):
    raw = bytes.fromhex(name)
    text = raw.decode('utf-8', 'backslashreplace')
    clean = ''.join(c if unicodedata.category(c)[0] != 'C' else '�' for c in text)
    return clean if clean.strip() else '网络 ' + name


def exchange(path, message):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(210 if message.startswith(('switch ', 'join ')) else 130 if path == RADIO else 14)
        sock.connect(path)
        if struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]:
            raise PermissionError('unexpected helper')
        sock.sendall(message.encode('ascii')+b'\n')
        with sock.makefile('rb') as reader:
            reply = reader.readline(65536)
        if not reply.endswith(b'\n'):
            raise OSError('no response')
        return reply.decode('ascii').strip()


def query(command):
    return json.loads(exchange(NEARBY, command))


def join(packet, expected):
    extended = re.fullmatch(EXTENDED, packet)
    if not extended and not re.fullmatch(PROFILE, packet):
        return 'invalid'
    name = packet.split()[0]
    state = query('status')
    if state['active'] == name:
        return 'already' if state['bound'] else 'waiting'
    if state['active'] != expected:
        return 'changed'
    if extended or expected:
        command = 'join '+(expected or '-') if extended else 'switch '+expected
        result = query(command+' '+packet)['result']
        if result != 'connected':
            return result
    else:
        result = exchange(RADIO, packet)
        if result != 'Wi-Fi connected.':
            return result[:2]
    check = query('status')
    if check['active'] != name or not check['bound']:
        return 'changed'
    return 'connected'


def init_gtk():
    global Gtk, GLib, Secret, Pango, schema, attrs
    import gi
    gi.require_version('Gtk', '3.0')
    gi.require_version('Secret', '1')
    from gi.repository import Gtk, GLib, Secret, Pango
    schema = Secret.Schema.new('org.kirin.Hi1105', Secret.SchemaFlags.NONE,
                               {'profile': Secret.SchemaAttributeType.STRING})
    attrs = {'profile': 'default'}


def icon(name, size=22):
    image = Gtk.Image.new_from_icon_name(name+'-symbolic', Gtk.IconSize.BUTTON)
    image.set_pixel_size(size)
    return image


def label(text, faint=False):
    item = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    if faint:
        item.get_style_context().add_class('dim-label')
    return item


def vertical(spacing=6, **kwargs):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **kwargs)


def signal_icon(dbm):
    strength = ('none' if dbm == -128 else 'excellent' if dbm >= -55 else
                'good' if dbm >= -67 else 'ok' if dbm >= -78 else 'weak')
    return icon('network-wireless-signal-'+strength, 26)


class Browser:
    def __init__(self):
        self.active = ''
        self.security = 'WPA2'
        self.rows = []
        self.busy = False
        self.window = Gtk.Window(title='Kirin Wi-Fi', default_width=480, default_height=610,
                                 icon_name='network-wireless')
        self.window.connect('destroy', lambda *_: Gtk.main_quit())
        bar = Gtk.HeaderBar(title='Kirin Wi-Fi', show_close_button=True)
        self.refresh = Gtk.Button(image=icon('view-refresh', 18), tooltip_text='重新扫描附近网络')
        self.refresh.connect('clicked', lambda *_: self.load('scan'))
        bar.pack_end(self.refresh)
        self.window.set_titlebar(bar)

        box = vertical(12, margin=18)
        self.window.add(box)
        card = Gtk.Frame()
        box.add(card)
        top = Gtk.Box(spacing=14, margin=15)
        card.add(top)
        self.symbol = icon('network-wireless', 30)
        top.add(self.symbol)
        details = vertical(3)
        top.pack_start(details, True, True, 0)
        self.name = label('正在读取连接…')
        self.name.get_style_context().add_class('title')
        self.state = label('Kirin Hi1105', True)
        details.add(self.name)
        details.add(self.state)
        self.forget = Gtk.Button(label='忘记记录', tooltip_text='忘记已保存的网络')
        self.forget.connect('clicked', self.clear)
        top.add(self.forget)

        self.search = Gtk.SearchEntry(placeholder_text='搜索附近的网络')
        self.search.connect('search-changed', lambda *_: self.render())
        box.add(self.search)
        line = Gtk.Box(spacing=8)
        self.count = label('附近的网络')
        line.pack_start(self.count, True, True, 0)
        self.spinner = Gtk.Spinner()
        line.add(self.spinner)
        box.add(line)
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN,
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        box.pack_start(scroll, True, True, 0)
        self.items = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.items.set_header_func(self.separator)
        self.items.connect('row-activated', lambda _, row: self.choose(row.info))
        scroll.add(self.items)
        self.empty = Gtk.Label(label='正在查找网络…', margin=20)
        self.items.set_placeholder(self.empty)
        self.note = Gtk.Label(xalign=0, wrap=True, max_width_chars=42, selectable=True)
        box.add(self.note)
        self.manual = Gtk.Button(label='手动输入网络名称…')
        self.manual.connect('clicked', lambda *_: self.choose(None))
        box.add(self.manual)

    @staticmethod
    def separator(row, previous):
        row.set_header(Gtk.Separator() if previous else None)

    def working(self, enabled, text):
        self.busy = enabled
        self.note.set_text(text)
        for widget in (self.refresh, self.forget, self.manual, self.items):
            widget.set_sensitive(not enabled)
        self.spinner.start() if enabled else self.spinner.stop()

    def run(self, task, done):
        def worker():
            try:
                result = task()
            except (OSError, ValueError, GLib.Error):
                result = None
            GLib.idle_add(done, result)
        threading.Thread(target=worker, daemon=True).start()

    def load(self, mode, message=''):
        self.working(True, message or '正在查找附近的网络…')
        def loaded(data):
            if data is None:
                self.working(False, message or '暂时无法读取无线状态，请稍后点右上角刷新。')
                self.empty.set_text('无线助手未响应')
                self.window.show_all()
                return
            self.active = data['active']
            self.security = data.get('security', 'WPA2')
            self.rows = data['rows']
            self.name.set_text(title(self.active) if self.active else '尚未连接 Wi-Fi')
            detail = '  ·  '+KINDS.get(self.security, self.security)
            self.state.set_text('已连接 · 局域网'+detail if self.active and data['bound'] else
                                '无线已连接 · 等待网络地址' if self.active else '请选择附近的网络')
            self.symbol.set_from_icon_name(('network-wireless-connected' if self.active else
                                            'network-wireless-offline')+'-symbolic', Gtk.IconSize.DND)
            self.render()
            self.window.show_all()
            self.working(False, message or ('点选网络后确认连接。仅连接你信任的网络。'
                                           if data['fresh'] else '显示最近的扫描结果，可点右上角刷新。'))
        self.run(lambda: query(mode), loaded)

    def render(self):
        text = self.search.get_text().strip().casefold()
        for row in self.items.get_children():
            row.destroy()
        n = 0
        for info in self.rows:
            name, kind, level, bands = info
            if name == self.active or text not in title(name).casefold():
                continue
            row = Gtk.ListBoxRow()
            row.info = info
            group = Gtk.Box(spacing=14, margin=12)
            row.add(group)
            group.add(signal_icon(level))
            body = vertical(3)
            group.pack_start(body, True, True, 0)
            body.add(label(title(name)))
            detail = KINDS.get(kind, kind)+'  ·  '+bands+' GHz'
            if level != -128:
                detail += '  ·  '+str(level)+' dBm'
            body.add(label(detail, True))
            if kind != 'open':
                group.add(icon('changes-prevent', 16))
            if kind in SUPPORTED:
                group.add(icon('go-next', 15))
            else:
                group.add(label('暂不支持', True))
                row.set_sensitive(False)
            self.items.add(row)
            n += 1
        self.count.set_text(('搜索结果' if text else '附近的网络')+'  ·  '+str(n))
        self.empty.set_text('没有匹配的网络' if text else '未发现其他网络，请刷新或手动输入')
        self.items.show_all()

    def dialog(self, title_text, action):
        dlg = Gtk.Dialog(title=title_text, transient_for=self.window, modal=True,
                         destroy_with_parent=True, default_width=380, resizable=False)
        dlg.add_button('取消', Gtk.ResponseType.CANCEL)
        button = dlg.add_button(action, Gtk.ResponseType.OK)
        button.get_style_context().add_class('suggested-action')
        dlg.set_default_response(Gtk.ResponseType.OK)
        area = dlg.get_content_area()
        area.set_margin_start(20)
        area.set_margin_end(20)
        area.set_margin_top(16)
        area.set_margin_bottom(16)
        area.set_spacing(10)
        return dlg, area

    def choose(self, info):
        if self.busy or (info and info[1] not in SUPPORTED):
            return
        dlg, area = self.dialog('连接 Wi-Fi', '切换网络' if self.active else '连接')
        entry = Gtk.Entry(placeholder_text='网络名称（SSID）')
        if info:
            area.add(label(title(info[0])))
        else:
            area.add(entry)
        choices = (['WPA2', 'WPA3'] if info and info[1]=='WPA2/WPA3' else
                   [info[1]] if info else [k for k in SUPPORTED if k != 'WPA2/WPA3'])
        mode = Gtk.ComboBoxText()
        for kind in choices:
            mode.append(kind, KINDS[kind])
        mode.set_active(0)
        mode.set_sensitive(len(choices)>1)
        area.add(mode)
        username = Gtk.Entry(placeholder_text='企业网络用户名')
        domain = Gtk.Entry(placeholder_text='认证服务器域名，如 radius.example.org')
        area.add(username)
        area.add(domain)
        password = Gtk.Entry(visibility=False, placeholder_text='Wi-Fi 密码',
                             input_purpose=Gtk.InputPurpose.PASSWORD, activates_default=True)
        area.add(password)
        reveal = Gtk.CheckButton(label='显示密码')
        reveal.connect('toggled', lambda w: password.set_visibility(w.get_active()))
        area.add(reveal)
        remember = Gtk.CheckButton(label='记住此网络，替换原自动连接记录', active=True)
        area.add(remember)
        tip = Gtk.Label(xalign=0, wrap=True, max_width_chars=32)
        warning = Gtk.Label(xalign=0, wrap=True, max_width_chars=34)
        area.add(warning)
        area.add(tip)
        def update(*_):
            kind = mode.get_active_id()
            for item in (username, domain):
                item.set_visible(kind == 'enterprise')
            password.set_text('')
            reveal.set_active(False)
            for item in (password, reveal):
                item.set_visible(kind not in ('open', 'OWE'))
            remember.set_visible(kind == 'WPA2')
            notes = {'open':'此网络未加密，确认信任后再连接。', 'OWE':'加密但不验证热点身份。',
                     'WPA3':'仅使用 SAE，未验证实机兼容性。',
                     'enterprise':'使用 PEAP / MSCHAPv2，验证系统信任的证书和指定服务器域名。'}
            text = notes.get(kind, '')
            if kind != 'WPA2':
                text += ' 仅本次连接，不替换自动连接记录。'
            if self.active:
                text += ' 切换会中断当前网络和 SSH。'
            warning.set_text(text.strip()+' 仅支持原控制电脑所在的局域网。')
            tip.set_text('')
            dlg.resize(380, 1)
        mode.connect('changed', update)
        dlg.show_all()
        update()
        while dlg.run() == Gtk.ResponseType.OK:
            ssid = bytes.fromhex(info[0]) if info else entry.get_text().encode()
            if ssid.hex() == self.active and ssid:
                tip.set_text('这个网络已连接。')
                continue
            kind = mode.get_active_id()
            try:
                packet = profile(ssid, kind, password.get_text().encode(),
                                 username.get_text().encode(), domain.get_text())
            except ValueError as exc:
                tip.set_text(str(exc))
                continue
            self.connect(packet, kind == 'WPA2' and remember.get_active(), False)
            break
        password.set_text('')
        dlg.destroy()

    def clear(self, *_):
        dlg, area = self.dialog('忘记已保存的网络？', '忘记')
        area.add(Gtk.Label(label='将删除唯一的自动连接记录，当前连接不会断开。'))
        dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK:
            try:
                Secret.password_clear_sync(schema, attrs, None)
                self.note.set_text('已清除自动连接记录。')
            except GLib.Error:
                self.note.set_text('无法清除，请先解锁登录密钥环。')
        dlg.destroy()

    def connect(self, packet, save, automatic):
        expected = '' if automatic else self.active
        self.working(True, '正在连接，请稍候…')
        def submit():
            # Boot must not depend on the optional scan bridge. Use the previous
            # radio protocol verbatim. Automatic requests never change the keyring.
            if automatic:
                reply = exchange(RADIO, packet)
                return 'connected' if reply == 'Wi-Fi connected.' else reply[:2]
            result = join(packet, expected)
            if result == 'connected' and save and re.fullmatch(PROFILE, packet):
                try:
                    if not Secret.password_store_sync(schema, attrs, Secret.COLLECTION_DEFAULT,
                                                      'Kirin Wi-Fi', packet, None):
                        return 'unsaved'
                except GLib.Error:
                    return 'unsaved'
            return result

        def finished(result):
            if automatic and result in ('connected', 'already'):
                Gtk.main_quit()
                return
            message = {'connected': '连接成功。', 'already': '已连接该网络。',
                       'unsaved': '已连接，但无法保存自动连接记录。',
                       'changed': '连接状态发生变化，请重新选择。',
                       'waiting': '已连接无线，正在等待地址。',
                       'restored': '切换失败，已恢复原网络。请检查密码和局域网范围。',
                       'lost': '切换失败，未确认原连接恢复。请刷新检查。',
                       'unsupported': '原厂无线程序未接受该配置。请核对认证方式。',
                       'W4': '认证失败，请检查密码、网络类型或证书设置。',
                       'W6': '未取得有效的局域网地址。'}.get(result, '未能确认连接，请刷新后重试。')
            self.load('scan' if automatic else 'list', message)
        self.run(submit, finished)

    def start(self, login):
        if login:
            for _ in range(80):
                if Path(RADIO).is_socket():
                    break
                time.sleep(.25)
            try:
                packet = Secret.password_lookup_sync(schema, attrs, None)
                if packet and re.fullmatch(PROFILE, packet):
                    self.connect(packet, False, True)
                    return
            except GLib.Error:
                pass
        self.window.show_all()
        self.load('scan')


if __name__ == '__main__':
    if os.getuid() != 1000 or 'kirin_partition' not in Path('/proc/cmdline').read_text().split():
        raise SystemExit(1)
    init_gtk()
    app = Browser()
    app.start(sys.argv[1:] == ['--login'])
    Gtk.main()
