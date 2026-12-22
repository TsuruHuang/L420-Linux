import json
import struct
import unittest
from unittest.mock import MagicMock
from pathlib import Path
from unittest.mock import patch

from trial.independent import wifi_panel as panel


class PanelTests(unittest.TestCase):
    info = dict(active='测试 Wi_Fi'.encode().hex(), security='WPA2', bound=True)

    def test_views(self):
        for route, dns, state, label in [
                (True, True, 'connected', '已配置网关和 DNS'),
                (True, False, 'no-route', '未配置 DNS'),
                (False, False, 'no-route', '仅局域网')]:
            view = panel.describe(self.info, route, dns)
            self.assertEqual(view, (state, '已连接 · 测试 Wi_Fi', 'WPA2 · ' + label))
        self.assertEqual(panel.describe(dict(self.info, bound=False), False, False)[0], 'acquiring')
        self.assertEqual(panel.describe(dict(self.info, active=''), True, True)[0], 'offline')

    def test_untrusted_names(self):
        self.assertEqual(panel.network_name(b'a\n_\xff'.hex()), 'a�_�')
        self.assertNotIn('\u202e', panel.network_name('a\u202eb'.encode().hex()))
        for bad in (None, '01 '*3, 'a', 'x1', 'ff'*33):
            with self.assertRaises(ValueError):
                panel.network_name(bad)

    def test_read_only_request(self):
        with patch.object(panel.socket, 'AF_UNIX', 1, create=True), \
                patch.object(panel.socket, 'SO_PEERCRED', 17, create=True), \
                patch.object(panel.socket, 'socket') as sock, patch.object(panel, 'link_state', return_value=('up', True)), \
                patch.object(panel.subprocess, 'check_output', return_value=b'Link 5 (wlan0): router') as dns:
            peer = sock.return_value.__enter__.return_value
            peer.getsockopt.return_value = struct.pack('3i', 20, 0, 0)
            stream = peer.makefile.return_value.__enter__.return_value
            stream.readline.return_value = json.dumps(self.info).encode()+b'\n'
            self.assertEqual(panel.read_status()[0], 'connected')
            peer.sendall.assert_called_once_with(b'status\n')
            self.assertEqual(dns.call_args.args[0], ['/usr/bin/resolvectl', 'dns', 'wlan0'])
            peer.getsockopt.return_value = struct.pack('3i', 20, 1000, 1000)
            with self.assertRaises(PermissionError):
                panel.read_status()
            self.assertEqual(peer.sendall.call_count, 1)

    def test_route_filter(self):
        with patch.object(Path, 'read_text', side_effect=[
                'up', 'eth0 00000000 00 03 0 0 0 00000000',
                'up', 'wlan0 00000000 00 03 0 0 0 00000000']):
            self.assertEqual(panel.link_state(), ('up', False))
            self.assertEqual(panel.link_state(), ('up', True))

    def test_startup_is_separate(self):
        f = Path(panel.__file__).with_name('kirin-wifi-panel.desktop')
        commands = [s for s in f.read_text(encoding='utf8').splitlines() if 'Exec=' in s]
        self.assertEqual(commands, ['Exec=kwifi-panel', 'TryExec=kwifi-panel'])
        self.assertEqual(panel.MANAGER, '/usr/local/bin/wifi')
        self.assertNotIn("'set_label'", Path(panel.__file__).read_text(encoding='utf8'))

    def test_only_suppress_fallback_when_native_is_active(self):
        gio, glib = MagicMock(), MagicMock()
        glib.Error = RuntimeError
        call = gio.bus_get_sync.return_value.call_sync
        for state in ({}, {'state': 3}, {'state': 1.0}):
            call.return_value.unpack.return_value = (state,)
            self.assertEqual(panel.native_menu_active(gio, glib), state.get('state') == 1)
        call.side_effect = RuntimeError()
        self.assertFalse(panel.native_menu_active(gio, glib))

    def test_extension_metadata(self):
        directory = Path(panel.__file__).parent / 'kirin-wifi@l420.local'
        metadata = json.loads((directory / 'metadata.json').read_bytes())
        self.assertEqual(metadata['uuid'], directory.name)
        self.assertEqual(metadata['shell-version'], ['42'])
        self.assertIn(panel.MANAGER, (directory / 'extension.js').read_text(encoding='utf8'))
