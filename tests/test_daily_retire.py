from tests.fixtures import scratch
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import daily_retire as host
from trial import daily_retire as worker


def sample():
    blocks=[b'# test\n']
    for name in ('22.04 Independent','22.04 Daily','24.04 GNOME Desktop','22.04 Maintenance RAM'):
        flags=b'kirin_daily\ninitrd /kirin-daily.gz /kirin-daily8-r1.gz' if name.endswith('Daily') else b'keep'
        blocks.append(b"'Ubuntu "+name.encode()+b"' {\n noresume "+flags+b'\n}\n')
    return b'menuentry '.join(blocks)


class Retirement(unittest.TestCase):
    def test_menu(self):
        data=sample()
        after=host.reduced(data)
        self.assertEqual(after.split(b'menuentry '),[data.split(b'menuentry ')[i] for i in (0,1,3,4)])
        for invalid in (data.replace(b'keep',b'/kirin-daily.gz'),data.replace(b'Independent',b'Other'),
                        after,data.replace(b'kirin_daily',b'other')):
            with self.assertRaises(ValueError):
                host.reduced(invalid)
        self.assertEqual(host.DROP,worker.DROP)

    def test_no_replay(self):
        with scratch(host.ib.archive.HERE/'references') as temp:
            folder=Path(temp)
            self.assertEqual(host.active_boot(folder,{},sample()),{})
            (folder/host.START).touch()
            with patch.object(host.ib.archive, 'unseal', return_value=b'{}'), self.assertRaises(ValueError):
                host.active_boot(folder,{},sample())
        for action in ('check','apply','audit'):
            code=host.source({},action,None)
            for token in (b'rmtree',b'--force',b'--lazy',b'mkfs',b'volume(8',b'reboot'):
                self.assertNotIn(token,code)
            self.assertIn(b"if mode=='apply':",code)
