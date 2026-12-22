import unittest
from unittest.mock import patch

from scripts.partition_wifi import payload
from trial import nearby as service, partition_wifi as gui

OLD, NEW = (b'0', '41'), (b'1', '42')
KEY = b'a'*64
PACKET = '42 '+KEY.decode()


class NearbyTests(unittest.TestCase):
    def test_networks(self):
        data = (b'bssid / frequency / signal level / flags / ssid\n'
                b'x\t2412\t-72\t[WPA2-PSK-CCMP][ESS]\t\\xe7\\xbd\\x91 A\n'
                b'y\t5200\t-41\t[WPA2-PSK-CCMP][ESS]\t\\xe7\\xbd\\x91 A\n'
                b'y\t5200\t-70\t[ESS]\t\\xe7\\xbd\\x91 A\n'
                b'z\t2422\t-80\t[ESS]\t\n'
                b'z\t2422\t-80\t[ESS]\t\\x00\\x00\nbad')
        rows = service.networks(data)
        self.assertEqual(len(rows), 2)
        self.assertEqual(gui.title(rows[0][0]), '网 A')
        self.assertEqual(rows[0][1:], ['WPA2', -41, '2.4 / 5'])
        self.assertEqual(rows[1][1], 'open')
        self.assertEqual(service.unescape(rb'a\\x20b'), rb'a\x20b')
        self.assertNotIn('\n', gui.title('410a42'))

    def test_kinds(self):
        for flag, kind in [(b'[WPA2-PSK+SAE-CCMP]', 'WPA2/WPA3'), (b'[WPA2-SAE-CCMP]', 'WPA3'),
                           (b'[WPA2-EAP-CCMP]', 'enterprise'), (b'[WEP][ESS]', 'other')]:
            self.assertEqual(service.protection(flag), kind)
        self.assertEqual(service.protection(b'[WPA2-OWE-CCMP][ESS]'), 'OWE')
        self.assertEqual(service.protection(b'[OWE-TRANS][ESS]'), 'other')
        self.assertEqual(service.protection(b'[WPS-PBC][ESS]'), 'open')

    def test_end_to_end_modes(self):
        for name, method, required in [
                ('WPA3', b'sae', [b'key_mgmt SAE', b'ieee80211w 2', b'sae_password 6162']),
                ('OWE', b'owe', [b'key_mgmt OWE', b'ieee80211w 2', b'owe_only 1']),
                ('open', b'open', [b'key_mgmt NONE']),
                ('enterprise', b'peap', [b'key_mgmt WPA-EAP', b'domain_match "radius.example.org"',
                                         b'ca_cert "/run/kirin-ssh/nearby-roots.pem"'])]:
            packet = gui.profile(b'B',name,b'ab',b'test','radius.example.org')
            with self.subTest(name=name), patch.object(service,'switch',return_value='connected') as join:
                self.assertFalse(gui.re.fullmatch(gui.PROFILE,packet))
                def backend(command):
                    if command == 'status':
                        return dict(active='42' if join.called else '', bound=join.called)
                    return service.handle(command.encode())
                with patch.object(gui,'query',side_effect=backend):
                    self.assertEqual(gui.join(packet,''),'connected')
                old, target, value, mode = join.call_args.args
                self.assertEqual((old,target,mode),(b'',b'42',method))
                fields = service.settings(mode, value)
                for field in required:
                    self.assertIn(field, fields)
                self.assertFalse(any(f.startswith(b'psk ') for f in fields))
        self.assertRegex(gui.profile(b'B','WPA2',b'abcdefgh'), gui.PROFILE)

    def test_untrusted_fields(self):
        for args in (b'bad\nhost.org 4142 4142', b'.. 4142 4142', b'test.com 0 ab',
                     b'radius.example.org" 4142 4344',b'example.org 41 42 43'):
            with self.assertRaises(ValueError):
                service.settings(b'peap',args)
        with self.assertRaises(ValueError):
            service.settings(b'sae',b'414200')
        with self.assertRaises(ValueError):
            service.settings(b'open',b'pass')
        with self.assertRaises(ValueError):
            gui.profile(b'B','enterprise',b'test',b'user','')
        with self.assertRaises(ValueError):
            gui.profile(b'B','WPA2',b'ab')

    def test_first_extended_join(self):
        with patch.object(service,'current',side_effect=[(None,''),NEW,NEW]), patch.object(
                service,'WANT') as want, patch.object(service,'renew',return_value=True), patch.object(
                service,'stage',return_value=b'1'), patch.object(service,'request',return_value=b'OK') as send:
            want.exists.return_value = False
            self.assertEqual(service.handle(b'join - 42 open'), {'result':'connected'})
            send.assert_called_once_with(b'SELECT_NETWORK 1')

    def test_failed_first_join(self):
        with patch.object(service,'current',return_value=(None,'')), patch.object(
                service,'WANT') as want, patch.object(service,'wait',return_value=False), patch.object(
                service,'stage',return_value=b'1'), patch.object(service,'request',return_value=b'OK') as send:
            want.exists.return_value = False
            self.assertEqual(service.handle(b'join - 42 owe'), {'result':'W4'})
            self.assertEqual(send.call_args.args, (b'REMOVE_NETWORK 1',))

    def test_rejected_profile_never_selected(self):
        with patch.object(service,'current',return_value=OLD), patch.object(
                service,'bound',return_value=True), patch.object(
                service,'request',side_effect=[b'1',b'OK',b'FAIL',b'OK']) as send:
            self.assertEqual(service.handle(b'join 41 42 sae 4142'),{'result':'unsupported'})
            self.assertEqual(send.call_args.args, (b'REMOVE_NETWORK 1',))
            self.assertFalse(any(c.args[0].startswith(b'SELECT') for c in send.call_args_list))

    def test_protocol(self):
        with patch.object(service, 'request') as cmd:
            for line in [b'STATUS', b'switch 41 42 '+KEY+b'\n', b'switch 41 4 '+KEY,
                         b'switch 41 42 '+b'x'*64, b'RECONFIGURE', b'GET_NETWORK 0 psk']:
                with self.assertRaises(ValueError):
                    service.handle(line)
            cmd.assert_not_called()
            cmd.side_effect = [b'header\n', b'id=0\nssid=A\nwpa_state=COMPLETED\n']
            self.assertEqual(service.handle(b'list')['active'], '41')
            self.assertEqual([call.args[0] for call in cmd.call_args_list], [b'SCAN_RESULTS', b'STATUS'])

    def test_unchanged(self):
        with patch.object(service, 'current', return_value=OLD), patch.object(service, 'stage') as stage:
            self.assertEqual(service.switch(b'42', b'41', KEY), 'changed')
            self.assertEqual(service.switch(b'41', b'41', KEY), 'changed')
            stage.assert_not_called()

    def attempt(self, checks, leases):
        with patch.object(service, 'current', side_effect=checks), patch.object(
                service, 'bound', return_value=True), patch.object(service, 'stage', return_value=b'1'), patch.object(
                service, 'request', return_value=b'OK') as send, patch.object(
                service, 'wait', side_effect=lambda fn, _: fn()), patch.object(
                service, 'renew', side_effect=leases):
            result = service.handle(b'switch 41 42 '+KEY)
            return result['result'], [c.args[0] for c in send.call_args_list]

    def test_switch(self):
        self.assertEqual(self.attempt([OLD, NEW, NEW], [True]),
                         ('connected', [b'SELECT_NETWORK 1', b'REMOVE_NETWORK 0']))

    def test_rollback(self):
        expected = ('restored', [b'SELECT_NETWORK 1', b'SELECT_NETWORK 0', b'REMOVE_NETWORK 1'])
        self.assertEqual(self.attempt([OLD, OLD, OLD], []), expected)
        self.assertEqual(self.attempt([OLD, NEW, OLD], [False, True]), expected)
        self.assertEqual(self.attempt([OLD, NEW, OLD], [False, False])[0], 'lost')

    def test_no_wrong_save(self):
        with patch.object(gui, 'query') as query, patch.object(gui, 'exchange') as exchange:
            exchange.return_value = 'Wi-Fi connected.'
            query.side_effect = [{'active': ''}, {'active': '41', 'bound': True}]
            self.assertEqual(gui.join(PACKET, ''), 'changed')
            exchange.assert_called_once_with(gui.RADIO, PACKET)
            query.side_effect = [{'active': '42', 'bound': True}]
            self.assertEqual(gui.join(PACKET, '41'), 'already')
            query.side_effect = [{'active': '41'}, {'result': 'connected'}, {'active': '42', 'bound': True}]
            self.assertEqual(gui.join(PACKET, '41'), 'connected')
            query.side_effect = [{'active': ''}, {'active': '42', 'bound': False}]
            self.assertEqual(gui.join(PACKET, ''), 'changed')

    def test_bundle(self):
        for restore in (False, True):
            code = payload(restore)
            self.assertNotIn(b'networkctl', code)
            self.assertNotIn(b'wpa_supplicant', code)
            self.assertNotIn(b'iw station', code)
            self.assertIn(b'kirin_partition', code)
            self.assertIn(b'CapabilityBoundingSet=', code)
            self.assertTrue(code.endswith(str(restore).encode()+b')\n'))
