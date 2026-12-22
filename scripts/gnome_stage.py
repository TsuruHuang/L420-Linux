"""GNOME Shell runtime subset from the pinned Ubuntu arm64 main archives, Windows only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts import desktop_stage, offline_net

CACHE = desktop_stage.v.REF/'gnome-lab'
PACKAGES = """adwaita-icon-theme at-spi2-common dconf-cli dconf-gsettings-backend dconf-service libsharpyuv0
evolution-data-server-common fonts-ubuntu geocode-glib-common gir1.2-accountsservice-1.0
gir1.2-adw-1 gir1.2-atk-1.0 gir1.2-atspi-2.0 gir1.2-freedesktop gir1.2-gck-2 gir1.2-gcr-4
gir1.2-gdesktopenums-3.0 gir1.2-gdkpixbuf-2.0 gir1.2-gdm-1.0 gir1.2-geoclue-2.0 gir1.2-gnomebg-4.0
gir1.2-gnomebluetooth-3.0 gir1.2-gnomedesktop-4.0 gir1.2-graphene-1.0 gir1.2-gstreamer-1.0
gir1.2-gtk-3.0 gir1.2-gtk-4.0 gir1.2-gweather-4.0 gir1.2-harfbuzz-0.0 gir1.2-ibus-1.0
gir1.2-mutter-14 gir1.2-nm-1.0 gir1.2-nma4-1.0 gir1.2-pango-1.0 gir1.2-polkit-1.0 gir1.2-rsvg-2.0
gir1.2-soup-3.0 gir1.2-upowerglib-1.0 gjs glib-networking glib-networking-common
glib-networking-services gnome-bluetooth-3-common gnome-desktop3-data gnome-session-bin
gnome-session-common gnome-settings-daemon-common gnome-shell gnome-shell-common
gnome-shell-extension-ubuntu-dock librsvg2-common
gsettings-desktop-schemas gtk-update-icon-cache hicolor-icon-theme iso-codes libaccountsservice0
libadwaita-1-0 libappstream5 libarchive13t64 libasound2-data libasound2t64 libasyncns0
libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libavahi-client3 libavahi-common-data
libavahi-common3 libcairo-script-interpreter2 libcamel-1.2-64t64 libcanberra0t64 libcolord2
libcups2t64 libcurl3t64-gnutls libdconf1 libdrm-amdgpu1 libduktape207 libdw1t64 libecal-2.0-3
libedataserver-1.2-27t64 libegl-mesa0 libeis1 libflac12t64 libgck-2-2 libgcr-4-4
libgdk-pixbuf2.0-bin libgdm1 libgeoclue-2-0 libgeocode-glib-2-0 libgjs0g libgl1-mesa-dri libgles2
libglib2.0-bin libglib2.0-data libglx-mesa0 libgnome-autoar-0-0 libgnome-bg-4-2t64
libgnome-bluetooth-3.0-13 libgnome-desktop-3-20t64 libgnome-desktop-4-2t64 libgraphene-1.0-0
libgstreamer1.0-0 libgtk-3-0t64 libgtk-3-common libgtk-4-1 libgtk-4-common libgweather-4-0t64
libgweather-4-common libharfbuzz-gobject0 libibus-1.0-5 libical3t64 libjson-glib-1.0-0
libjson-glib-1.0-common liblcms2-2 libllvm20 libltdl7 libmozjs-115-0t64 libmp3lame0 libmpg123-0t64
libmutter-14-0 libnm0 libnma-common libnma-gtk4-0 libnspr4 libnss3 libogg0 libopus0
libpipewire-0.3-0t64 libpolkit-agent-1-0 libpolkit-gobject-1-0 libproxy1v5 libpulse-mainloop-glib0
libpulse0 libsecret-1-0 libsecret-common libsensors-config libsensors5 libsndfile1 libsoup-3.0-0
libsoup-3.0-common libspa-0.2-modules libstartup-notification0 libstemmer0d libtdb1
libupower-glib3 libvorbis0a libvorbisenc2 libvorbisfile3 libvulkan1 libwayland-client0
libwayland-cursor0 libwayland-egl1 libwebrtc-audio-processing1 libx11-xcb1 libxcb-dri3-0
libxcb-glx0 libxcb-present0 libxcb-randr0 libxcb-res0 libxcb-sync1 libxcb-util1 libxcb-xfixes0
libxcb-xkb1 libxcomposite1 libxcursor1 libxdamage1 libxkbcommon-x11-0 libxkbcommon0
libxkbregistry0 libxmlb2 libxtst6 libxxf86vm1 mesa-libgallium mutter-common mutter-common-bin
shared-mime-info sound-theme-freedesktop ubuntu-session ubuntu-wallpapers yaru-theme-gnome-shell""".split()


def stage(fetch=False):
    CACHE.mkdir(exist_ok=True)
    records = offline_net.inputs(PACKAGES)

    def get(item):
        path = CACHE/Path(item['Filename']).name
        try:
            desktop_stage.obtain(path, item['Filename'], item['SHA256'], fetch)
            offline_net.verify(path, item)
        except Exception:
            print('Missing or invalid:', path.name, flush=True)
            return 0
        return int(item['Size'])

    with ThreadPoolExecutor(max_workers=6) as pool:
        sizes = list(pool.map(get, records.values()))
    desktop_stage.v.require(all(sizes), 'GNOME package verification failed')
    print(len(records), 'GNOME packages verified, bytes', sum(sizes), flush=True)
    return records


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    stage(parser.parse_args().fetch)
