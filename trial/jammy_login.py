"""Build a normal-login variant of the RAM Wi-Fi form for persistence tests."""
from trial.system_build import replace


def form(preview):
    app = replace(preview, b'kirin_jammy_ram', b'kirin_jammy_login')
    app = replace(app, b"""remember = Gtk.CheckButton(label='RAM preview - no saved credentials',active=False)
    remember.set_sensitive(False)""",
                  b"remember = Gtk.CheckButton(label='Remember in Ubuntu login keyring',active=True)")
    app = replace(app,b'# No stored networks in a disposable session.',b'box.add(forget)')
    # The greeter may appear before the original client. Never treat carrier
    # as proof of authentication and don't send a saved record to a user socket.
    app = replace(app,b'    window = Gtk.Window',b"""    if automatic and not sockpath.is_socket():
        import time
        for _ in range(80):
            time.sleep(.25)
            if sockpath.is_socket():
                break
    window = Gtk.Window""")
    app = replace(app,b'            peer.sendall(packet.encode',b"""            import struct
            _,uid,_ = struct.unpack('3i',peer.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid != 0:
                raise PermissionError('radio owner')
            peer.sendall(packet.encode""")
    compile(app,'jammy-login-wifi','exec')
    return app
