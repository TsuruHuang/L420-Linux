"""Exercise the removal program with fake data and no filesystem calls."""
import contextlib
import io
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from lab.build import check
from scripts import daily_storage as s


class Storage(unittest.TestCase):
    def setUp(self):
        self.stamps={name:[1,n,(16 if role=='home' else 32)<<30,0,1,5000]
                     for n,(name,role) in enumerate({**s.OLD,**s.LIVE}.items())}
        self.deleted=[]

    def simulate(self,changed=None,busy=None):
        cfg=dict(before=self.stamps)
        def st(name):
            dev,ino,n,x,y,b=self.stamps[name]
            return NS(st_dev=dev,st_ino=ino,st_size=n,st_blocks=b,st_mtime_ns=x+int(name==changed),st_ctime_ns=y)
        os=Mock(O_NOFOLLOW=1,O_DIRECTORY=2,O_RDONLY=0)
        os.stat.side_effect=lambda name,**_:st(name)
        os.unlink.side_effect=lambda name,**_:self.deleted.append(name)
        def paths(path):
            if path=='/proc':
                return NS(glob=lambda _:[Path('fake')] if busy else [])
            return NS(glob=lambda _:[NS(read_text=lambda:'1')])
        def checked(_,name,kind):
            self.assertEqual(kind,{**s.OLD,**s.LIVE}[name])
            return Path('fake')/name,st(name)
        with patch.object(Path,'iterdir',return_value=[NS(stat=lambda:st(busy))]),contextlib.redirect_stdout(io.StringIO()):
            exec('def stamp(st):'+s.BASE.split('def stamp(st):')[1]+s.RETIRE,
                 dict(sys=NS(argv=['',json.dumps(cfg)]),json=json,guard=lambda _:None,
                      require=check,checked=checked,Path=paths,os=os))

    def test_exact_set(self):
        self.simulate()
        self.assertEqual(self.deleted,list(s.OLD))
        self.assertEqual(len(self.deleted),11)
        self.assertTrue(s.LIVE.keys().isdisjoint(self.deleted))

    def test_changed_or_in_use(self):
        for kw in (dict(changed='home.img'),dict(changed='desktop.img'),dict(busy='desktop.img')):
            with self.assertRaises(ValueError):
                self.simulate(**kw)
            self.assertFalse(self.deleted)

    def test_unexpected_identity(self):
        self.stamps['desktop.img']=self.stamps['system.img']
        with self.assertRaises(ValueError):
            s.plan(dict(missing=[]),self.stamps)
        with self.assertRaises(ValueError):
            self.simulate()
        self.assertFalse(self.deleted)
