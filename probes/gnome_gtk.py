"""One small GTK window using a private Vulkan driver, with automatic close."""
import json
import os
from pathlib import Path
import signal


def main():
    base = Path('/home/ubuntu/kirin-mali')
    if (os.getuid() != 1000 or 'kirin_station' not in Path('/proc/cmdline').read_text().split()
            or not Path('/etc/kirin/workstation-v1').is_file()
            or os.environ.get('VK_DRIVER_FILES') != str(base/'vendor.json')
            or os.environ.get('LD_LIBRARY_PATH') != str(base)
            or os.environ.get('DISPLAY') != ':7'
            or os.environ.get('GSK_RENDERER') != 'vulkan'):
        raise SystemExit('wrong desktop session')
    signal.alarm(12)
    import sys
    sys.path.append('/usr/lib/python3/dist-packages')
    import gi
    gi.require_version('Gtk', '4.0')
    from gi.repository import Gtk, GLib
    loop = GLib.MainLoop()
    window = Gtk.Window(title='Kirin  /  GTK 4')
    window.set_default_size(420, 160)
    window.set_child(Gtk.Label(label='Ubuntu  ·  GTK 4\nGraphics test  /  Auto-close'))
    window.present()

    def check():
        renderer = window.get_renderer()
        name = renderer.__gtype__.name if renderer else 'None'
        mapped = (str(base/'libmali.so.0.23.0') in Path('/proc/self/maps').read_text())
        print(json.dumps(dict(renderer=name, mali_loaded=mapped,
                              visible=window.get_mapped(), frames=window.get_frame_clock().get_frame_counter()
                              if window.get_frame_clock() else 0)), flush=True)
        loop.quit()
        return False

    GLib.timeout_add(2400, check)
    loop.run()
    window.destroy()


if __name__ == '__main__':
    main()
