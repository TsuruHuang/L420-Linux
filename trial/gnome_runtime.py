# Inserted into the accepted RAM desktop supervisor at build time.
def configure_gnome():
    import secrets
    Path('/dev/shm').mkdir(exist_ok=True)
    Path('/dev/shm').chmod(0o1777)
    Path('/etc/machine-id').write_text(secrets.token_hex(16)+'\n')
    apps = Path('/usr/share/applications')
    for key, title, icon, command, wmclass in [
            ('terminal', 'Ubuntu Terminal', 'utilities-terminal', '/bin/bash /panel/desk_terminal', 'XTerm'),
            ('notes', '记事本', 'accessories-text-editor', '/usr/bin/python3 -ISB /panel/desk_app.py notes', 'KirinNotes'),
            ('wifi', 'Wi-Fi', 'network-wireless', '/usr/bin/touch /run/desk/open', 'KirinRadio'),
            ('leave', '返回文字', 'system-log-out', '/usr/bin/touch /run/desk/leave', 'KirinLeave')]:
        (apps/('kirin-'+key+'.desktop')).write_text(
            f'[Desktop Entry]\nType=Application\nName={title}\nExec={command}\n'
            f'Icon={icon}-symbolic\nStartupWMClass={wmclass}\nTerminal=false\n')
    schema = Path('/usr/share/glib-2.0/schemas')
    (schema/'99_kirin.gschema.override').write_text("""[org.gnome.desktop.interface]
enable-animations=false
icon-theme='Adwaita'
text-scaling-factor=1.35
[org.gnome.desktop.background]
picture-uri='file:///usr/share/backgrounds/warty-final-ubuntu.png'
picture-uri-dark='file:///usr/share/backgrounds/warty-final-ubuntu.png'
[org.gnome.desktop.session]
idle-delay=0
[org.gnome.desktop.lockdown]
disable-lock-screen=true
disable-log-out=true
[org.gnome.shell]
welcome-dialog-last-shown-version='46.0'
favorite-apps=['kirin-terminal.desktop','kirin-notes.desktop','kirin-wifi.desktop','kirin-leave.desktop']
[org.gnome.shell.extensions.dash-to-dock]
show-trash=false
show-mounts=false
dock-fixed=true
dash-max-icon-size=60
""")
    for cmd in [['update-mime-database', '/usr/share/mime'],
                ['gtk-update-icon-cache', '-f', '/usr/share/icons/Adwaita'],
                ['glib-compile-schemas', str(schema)],
                ['/usr/lib/aarch64-linux-gnu/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders', '--update-cache'],
                ['gio-querymodules', '/usr/lib/aarch64-linux-gnu/gio/modules']]:
        sp.run(cmd, check=True, timeout=25)
    ENV.update(LIBGL_ALWAYS_SOFTWARE='1', GALLIUM_DRIVER='llvmpipe', LP_NUM_THREADS='3',
               XDG_SESSION_TYPE='x11', XDG_CURRENT_DESKTOP='ubuntu:GNOME',
               XDG_SESSION_DESKTOP='ubuntu', XDG_SESSION_CLASS='user', GNOME_SHELL_SESSION_MODE='ubuntu',
               NO_AT_BRIDGE='1', GSETTINGS_BACKEND='memory', GTK_A11Y='none',
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=/run/desk/local-bus')


def run_desktop(server):
    with open('/dev/tty1', 'rb', buffering=0) as tty:
        session = app(['dbus-run-session', '--', 'python3', '-ISBu', '/panel/gnome_session.py'], tty)
    try:
        start = time.monotonic()
        while session.poll() is None and not aborted:
            require(server.poll() is None, 'display closed')
            elapsed = time.monotonic()-start
            require(elapsed < 150 or (RUN/'started').exists(), 'GNOME startup timeout')
            if elapsed >= LIMIT:
                return
            time.sleep(.25)
        require(aborted or session.returncode == 0, 'GNOME session ended unexpectedly')
    finally:
        stop(session)
