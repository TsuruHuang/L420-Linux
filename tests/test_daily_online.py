import unittest
from unittest.mock import patch

from trial import daily_online as net


class Online(unittest.TestCase):
    local = '10.8.0.2/24'
    gw = '10.8.0.1'

    def test_missing_then_ready(self):
        actions = net.plan(self.local, self.gw, [], [], 'no')
        self.assertEqual(actions, [(net.DNS, 'dns', 'wlan0', self.gw),
                                   (net.DNS, 'default-route', 'wlan0', 'yes'),
                                   (net.IP, 'route', 'add', 'default', 'via', self.gw, 'dev', 'wlan0')])
        routes = [{'dev': 'wlan0', 'gateway': self.gw}]
        self.assertEqual(net.plan(self.local, self.gw, routes, [self.gw], 'yes'), [])
        self.assertEqual(net.plan(self.local, self.gw, routes, [], 'no'), actions[:2])

    def test_refuses_conflicting_settings(self):
        for router in ['10.8.0.0', '10.8.0.255', '10.8.0.2', '10.9.0.1']:
            with self.assertRaises(SystemExit):
                net.plan(self.local, router, [], [], 'no')
        for routes, dns in [([{'dev': 'tun0'}], []), ([], ['10.8.0.4'])]:
            with self.assertRaises(SystemExit):
                net.plan(self.local, self.gw, routes, dns, 'no')

    def test_simulated_resolver(self):
        values = ['[{"addr_info":[{"scope":"global","local":"10.8.0.2","prefixlen":24}]}]',
                  '[]', 'Link 5 (wlan0):', 'Link 5 (wlan0): no']
        with patch.object(net, 'read', side_effect=values), \
                patch.object(net.Path, 'read_text', return_value='10.8.0.0/24 10.8.0.1'):
            self.assertEqual(len(net.state()), 3)
