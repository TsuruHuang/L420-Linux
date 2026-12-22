import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trial.independent import online as o


class OnlineTests(unittest.TestCase):
    gateway = '10.10.0.1'
    cfg = dict(network='10.10.0.0/24', gateway=gateway, ssid_sha256=hashlib.sha256(b'test').hexdigest())
    radio = (1, b'test'.hex(), 'WPA2')
    route = dict(dev='wlan0', gateway=gateway, protocol='static', metric=650)

    def test_dhcp_validates_and_uses_actual_dns(self):
        cidr='10.10.0.2/24'
        dns=['10.10.0.8','10.10.0.9']
        result=o.dhcp_options(cidr,[cidr,self.gateway,' '.join(dns+dns)])
        self.assertEqual(result,(self.gateway,dns))
        self.assertEqual(o.plan(self.gateway,[],[],'no',False,True,dns)[0][3:],tuple(dns))
        for router,server in [('', ''),('10.10.0.2',''),('10.10.1.1',''),(self.gateway,'bad'),
                              (self.gateway,'127.0.0.1'),(self.gateway,'224.0.0.1')]:
            with self.assertRaises(ValueError):
                o.dhcp_options(cidr,[cidr,router,server])
        with self.assertRaises(ValueError):
            o.dhcp_options(cidr,['10.10.0.3/24',self.gateway,''])

    def test_new_lease_replaces_only_owned_settings(self):
        with tempfile.TemporaryDirectory() as d, patch.object(o,'OWNED',Path(d)/'owned'), \
                patch.object(o,'eligible',return_value=(self.gateway,['10.10.0.8'])), \
                patch.object(o,'reconcile') as apply:
            o.OWNED.write_text('10.9.0.1 10.9.0.3')
            o.automatic(True)
            self.assertEqual(apply.call_args_list[0].args,('10.9.0.1',False,['10.9.0.3']))
            self.assertEqual(apply.call_args.args,(self.gateway,True,['10.10.0.8']))
            apply.reset_mock()
            o.automatic(False)
            apply.assert_called_once_with('10.9.0.1',False,['10.9.0.3'])

    def test_known_wlan(self):
        self.assertTrue(o.authorized(self.cfg, '10.10.0.2/24', self.radio))
        for cidr in ['10.10.0.1/24', '10.10.1.2/24', '10.10.0.2/16']:
            self.assertFalse(o.authorized(self.cfg, cidr, self.radio))
        for radio in [(1, '11', 'WPA2'), (1, self.radio[1], 'open'), (None, '', '')]:
            self.assertFalse(o.authorized(self.cfg, '10.10.0.2/24', radio))
        for gateway in ['10.10.0.0', '10.10.0.255', '10.10.1.1']:
            self.assertFalse(o.authorized(dict(self.cfg, gateway=gateway), '10.10.0.2/24', self.radio))

    def test_apply_then_renew(self):
        p = o.plan(self.gateway, [], [], 'no', False, True)
        self.assertEqual(p[:2], [(o.DNS, 'dns', o.DEV, self.gateway),
                                  (o.DNS, 'default-route', o.DEV, 'yes')])
        self.assertEqual(p[2][:5], (o.IP, '-4', 'route', 'add', 'default'))
        self.assertEqual(o.plan(self.gateway, [self.route], [self.gateway], 'yes', True, True), [])

    def test_resolver_uses_current_index_only(self):
        with patch.object(o.Path, 'read_text', side_effect=['7', '11', '0']), \
                patch.object(o.sp, 'check_output', return_value='ok') as call:
            o.run(o.DNS, 'dns', o.DEV, self.gateway)
            self.assertEqual(call.call_args.args[0], (o.DNS, 'dns', '7', self.gateway))
            o.run(o.DNS, 'default-route', o.DEV, 'yes')
            self.assertEqual(call.call_args.args[0], (o.DNS, 'default-route', '11', 'yes'))
            with self.assertRaises(ValueError):
                o.run(o.DNS, 'dns', o.DEV)
            self.assertEqual(call.call_count, 2)

    def test_conflict(self):
        for routes, servers in [([dict(dev='usb0')], []), ([], ['10.10.0.3']),
                                ([self.route], []), ([], [self.gateway])]:
            self.assertIsNone(o.plan(self.gateway, routes, servers, 'no', False, True))
            self.assertEqual(o.plan(self.gateway, routes, servers, 'yes', False, False), [])

    def test_leave_only_own(self):
        other = dict(self.route, metric=500)
        self.assertEqual(o.plan(self.gateway, [other], ['10.10.0.4'], 'yes', True, False), [])
        p = o.plan(self.gateway, [other, self.route], [self.gateway], 'yes', True, False)
        self.assertEqual(len(p), 3)
        self.assertEqual(p[0][3], 'del')
        self.assertEqual(p[0][-1], '650')
        self.assertEqual(p[-1], (o.DNS, 'dns', o.DEV, ''))

    def test_route_disappears_during_disconnect(self):
        import json
        with tempfile.TemporaryDirectory() as d, patch.object(o,'OWNED',Path(d)/'marker'), \
                patch.object(o,'run',side_effect=[json.dumps([self.route]),'Link: '+self.gateway,
                    'Link: yes',subprocess.CalledProcessError(2,'ip'),'[]','','']) as run:
            o.OWNED.write_text(self.gateway)
            o.reconcile(self.gateway,False)
            self.assertFalse(o.OWNED.exists())
            self.assertEqual(run.call_args.args,(o.DNS,'dns',o.DEV,''))

    def test_rollback(self):
        with tempfile.TemporaryDirectory() as d, patch.object(o, 'OWNED', Path(d)/'marker'), \
                patch.object(o, 'run', side_effect=[
                    '[]', 'Link: ', 'Link: no', '', '', subprocess.TimeoutExpired('ip', 3),
                    '[]', 'Link: '+self.gateway, 'Link: yes', '', '']) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                o.reconcile(self.gateway, True)
            self.assertFalse(o.OWNED.exists())
            self.assertEqual(run.call_args.args, (o.DNS, 'dns', o.DEV, ''))

    def test_lease_transition(self):
        with tempfile.TemporaryDirectory() as d, patch.object(o, 'STATE', Path(d)), \
                patch.object(o, 'run', return_value='[{"addr_info":[{"scope":"global","local":"10.10.0.2","prefixlen":24}]}]'), \
                patch.object(o.runpy, 'run_path', return_value={'association': lambda: self.radio}):
            self.assertFalse(o.eligible(self.cfg))
            (o.STATE/'address-wanted').touch()
            (o.STATE/'address-applied').write_text('10.10.0.2/24')
            (o.STATE/'address-result').write_text('bound')
            self.assertTrue(o.eligible(self.cfg))
            (o.STATE/'address-applied').write_text('10.10.0.3/24')
            self.assertFalse(o.eligible(self.cfg))
