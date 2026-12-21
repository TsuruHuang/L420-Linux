'use strict';

// GNOME Shell 42 (Ubuntu 22.04 Independent). Never run the radio from the shell.
const {Gio, GLib, St} = imports.gi;
const Main = imports.ui.main;
const PopupMenu = imports.ui.popupMenu;
const Util = imports.misc.util;

class KirinMenu {
    enable() {
        const panel = Main.panel.statusArea.aggregateMenu;
        if (!panel || !panel._indicators || !panel.menu)
            throw new Error('Kirin Wi-Fi needs GNOME Shell 42');
        this.panel = panel;
        try {
            this.icon = new St.Icon({style_class: 'system-status-icon',
                icon_name: 'network-wireless-acquiring-symbolic'});
            panel._indicators.insert_child_at_index(this.icon, 0);
            this.row = new PopupMenu.PopupSubMenuMenuItem('Wi-Fi', true);
            this.row.icon.icon_name = this.icon.icon_name;
            this.info = new PopupMenu.PopupMenuItem('正在读取连接…', {
                reactive: false, can_focus: false,
            });
            this.row.menu.addMenuItem(this.info);
            this.row.menu.addAction('管理 Wi-Fi…', () => Util.spawn(['/usr/local/bin/wifi']));
            this.row.menu.addAction('刷新连接状态', () => this.refresh());
            // Immediately after the volume/brightness section on Ubuntu 22.04.
            panel.menu.addMenuItem(this.row, 3);
            this.openId = panel.menu.connect('open-state-changed', (_menu, open) => {
                if (open)
                    this.refresh();
            });
            this.timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 60, () => {
                this.refresh();
                return GLib.SOURCE_CONTINUE;
            });
            this.refresh();
        } catch (err) {
            this.disable();
            throw err;
        }
    }

    refresh() {
        if (!this.row || this.pending)
            return;
        // NetworkManager is asynchronous and does not own this WLAN.
        const wifi = this.panel._network?._devices?.wireless?.actor;
        if (wifi && !this.stock) {
            this.stock = wifi;
            this.wasVisible = wifi.visible;
            wifi.hide();
        }
        const helper = GLib.build_filenamev([GLib.get_home_dir(), 'bin', 'kwifi-panel']);
        try {
            const child = Gio.Subprocess.new([helper, '--status'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this.pending = child;
            child.communicate_utf8_async(null, null, (proc, result) => {
                if (this.pending !== proc)
                    return;
                this.pending = null;
                try {
                    const [, text] = proc.communicate_utf8_finish(result);
                    if (!proc.get_successful())
                        throw new Error('No status');
                    const [icon, title, detail] = JSON.parse(text);
                    if (!['offline', 'connected', 'acquiring', 'no-route'].includes(icon) ||
                        typeof title !== 'string' || typeof detail !== 'string')
                        throw new Error('Invalid status');
                    this.display(icon, title, detail);
                } catch (_) {
                    this.unavailable();
                }
            });
        } catch (_) {
            this.pending = null;
            this.unavailable();
        }
    }

    display(icon, title, detail) {
        this.icon.icon_name = 'network-wireless-' + icon + '-symbolic';
        this.row.icon.icon_name = this.icon.icon_name;
        this.row.label.text = title.startsWith('Wi-Fi') ? title : 'Wi-Fi · ' + title;
        this.info.label.text = detail;
    }

    unavailable() {
        this.display('offline', 'Wi-Fi', '暂时无法读取连接');
    }

    disable() {
        if (this.openId)
            this.panel.menu.disconnect(this.openId);
        if (this.timer)
            GLib.source_remove(this.timer);
        this.openId = this.timer = 0;
        this.pending = null;
        this.row?.destroy();
        this.icon?.destroy();
        if (this.stock)
            this.stock.visible = this.wasVisible;
        this.row = this.icon = this.stock = this.panel = null;
    }
}

function init() {
    return new KirinMenu();
}
