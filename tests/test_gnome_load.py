import unittest

from probes import gnome_load as bench


class LoadTest(unittest.TestCase):
    def test_per_core_and_overall(self):
        start = (10, [0]*8, {'gnome-shell':10,'Xorg':2})
        end = (12, [200,0,100,1200,100,0,0,0], {'gnome-shell':260,'Xorg':22})
        self.assertEqual(bench.delta(start,end,100),
                         {'seconds':2,'busy':18.75,'gnome-shell':125.0,'Xorg':10.0})
        self.assertEqual(bench.delta((1,start[1],{}),(2,end[1],{}),100)['busy'],18.75)

    def test_schedule(self):
        for order in bench.ORDERS:
            self.assertEqual(sorted(order),[0,1])
        self.assertEqual(bench.percentile(list(range(1,161)),.95),152)
        compile(bench.SOURCE,'<test>','exec')
