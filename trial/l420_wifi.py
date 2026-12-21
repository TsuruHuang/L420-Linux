#!/usr/bin/python3 -IB
"""Only the logged-in GNOME user talks to the isolated Hi1105 client."""
import hashlib
import os
from pathlib import Path
import re
import socket
import sys
import threading

import gi
gi.require_version('Gtk','3.0')
gi.require_version('Secret','1')
from gi.repository import Gtk, Secret, GLib

schema = Secret.Schema.new('org.kirin.Hi1105',Secret.SchemaFlags.NONE,
                           {'profile':Secret.SchemaAttributeType.STRING})
attrs = {'profile':'default'}
sockpath = Path('/run/kirin-radio')


def connected():
    try:
        return Path('/sys/class/net/wlan0/carrier').read_text().strip()=='1'
    except OSError:
        return False


def submit(packet,save):
    result = 'Wi-Fi service unavailable. Check the radio or the current connection.'
    try:
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(120)
            peer.connect(str(sockpath))
            peer.sendall(packet.encode('ascii')+b'\n')
            result = peer.recv(256).decode('ascii').strip() or result
        if result=='Wi-Fi connected.' and save:
            try:
                if not Secret.password_store_sync(schema,attrs,Secret.COLLECTION_DEFAULT,
                                                  'Kirin Wi-Fi',packet,None):
                    result += ' Could not save to login keyring.'
            except GLib.Error:
                result += ' Could not save to login keyring.'
    except OSError:
        pass
    GLib.idle_add(finished,result)


def finished(result):
    status.set_text(result)
    password.set_text('')
    form.set_sensitive(not connected())
    forget.set_sensitive(True)
    if result=='Wi-Fi connected.' and automatic:
        Gtk.main_quit()
    else:
        window.show_all()
    return False


def start(packet,save):
    status.set_text('Connecting with the original Wi-Fi driver...')
    form.set_sensitive(False)
    forget.set_sensitive(False)
    threading.Thread(target=submit,args=(packet,save),daemon=True).start()


def connect(*unused):
    ssid = name.get_text().encode()
    key = password.get_text().encode()
    if not (1<=len(ssid)<=32 and 8<=len(key)<=63):
        status.set_text('Check network name and WPA2 password length.')
        return
    password.set_text('')
    start(ssid.hex()+' '+hashlib.pbkdf2_hmac('sha1',key,ssid,4096,32).hex(),remember.get_active())


def clear(*unused):
    try:
        Secret.password_clear_sync(schema,attrs,None)
        status.set_text('Saved profile removed. Active connection lasts until restart.')
    except GLib.Error:
        status.set_text('Could not unlock the login keyring.')


def main():
    global window, status, name, password, remember, form, forget, automatic
    if os.getuid()!=1000 or 'kirin_noble' not in Path('/proc/cmdline').read_text().split():
        return
    automatic = sys.argv[1:]==['--login']
    if automatic and connected():
        return
    window = Gtk.Window(title='Wi-Fi  |  Kirin Hi1105')
    window.set_border_width(24)
    window.set_default_size(415,-1)
    window.connect('destroy',Gtk.main_quit)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
    window.add(box)
    status = Gtk.Label(label='Connected to local network' if connected() else 'WPA2 personal  /  Local network')
    status.set_line_wrap(True)
    box.add(status)
    form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
    box.add(form)
    name = Gtk.Entry(placeholder_text='Network name')
    password = Gtk.Entry(placeholder_text='Wi-Fi password',visibility=False)
    password.set_input_purpose(Gtk.InputPurpose.PASSWORD)
    remember = Gtk.CheckButton(label='Remember in Ubuntu login keyring',active=True)
    button = Gtk.Button(label='Connect')
    button.get_style_context().add_class('suggested-action')
    password.connect('activate',connect)
    button.connect('clicked',connect)
    for item in (name,password,remember,button):
        form.add(item)
    forget = Gtk.Button(label='Forget saved network')
    forget.connect('clicked',clear)
    box.add(forget)
    form.set_sensitive(not connected() and sockpath.is_socket())
    if not sockpath.is_socket():
        status.set_text('Radio service unavailable.')
    packet = None
    if automatic and sockpath.is_socket():
        try:
            packet = Secret.password_lookup_sync(schema,attrs,None)
        except GLib.Error:
            status.set_text('Unable to unlock the login keyring.')
    if packet and re.fullmatch(r'(?:[0-9a-f]{2}){1,32} [0-9a-f]{64}',packet):
        start(packet,False)
    else:
        window.show_all()
    Gtk.main()


if __name__=='__main__':
    main()
