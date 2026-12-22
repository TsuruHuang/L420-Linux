import json
from unittest import TestCase,mock

from scripts import noble_compact as c


class CompactTests(TestCase):
    def test_pair_sizes_and_boot_override(self):
        original=dict(parts=c.mp.layout(c.mp.FULL),disk='sdd',system_size=32<<30,size=16<<30,
                      home='a',system='b',extra={'v':3})
        def fake(b):return 'old program',json.loads(b)
        old=json.dumps(original).encode()
        with mock.patch.object(c,'configuration',side_effect=fake), \
                mock.patch.object(c.split_build,'station',side_effect=lambda cfg,_:json.dumps(cfg).encode()):
            current=json.loads(c.revised(old,b''))
            self.assertEqual(current,dict(original,system_size=6<<30,size=2<<30))
            with self.assertRaises(ValueError):
                c.revised(json.dumps(current).encode(),b'')

    def test_boot_record_blocks_incomplete_switch(self):
        with mock.patch.object(c,'mark',side_effect=lambda mode,started=False:mock.Mock(exists=lambda:started)), \
                mock.patch.object(c.arc,'unseal',side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):
                c.current_boot({})

    def test_completed_switch_changes_one_boot_digest(self):
        before={'system_size':32<<30,'size':16<<30,'marker':'paired'}
        after=dict(before,system_size=6<<30,size=2<<30)
        old,new=map(lambda cfg:json.dumps(cfg).encode(),(before,after))
        boot={'/other':'unchanged','/'+c.LAYER:c.ib.sha(old)}
        ticket=json.dumps(dict(before=c.ib.sha(old),after=c.ib.sha(new))).encode()
        sealed={c.mark('activate',True):ticket,
                c.mark('activate'):json.dumps(dict(ticket=c.ib.sha(ticket))).encode(),
                c.ROOT/'layer-original.dpapi':old,c.ROOT/'layer-compact.dpapi':new}
        with mock.patch('pathlib.Path.exists',return_value=True), \
             mock.patch.object(c.arc,'unseal',side_effect=sealed.__getitem__), \
             mock.patch.object(c,'configuration',side_effect=lambda b:(b'loader',json.loads(b))):
            self.assertEqual(c.current_boot(boot),{'/other':'unchanged','/'+c.LAYER:c.ib.sha(new)})
            self.assertEqual(boot['/'+c.LAYER],c.ib.sha(old))
            sealed[c.ROOT/'layer-compact.dpapi']=old
            with self.assertRaises(ValueError):
                c.current_boot(boot)

    def test_scoped_resize(self):
        s=c.program()
        ns={}
        exec(s,ns)
        self.assertEqual(ns['SIZES'],c.SIZES)
        self.assertEqual(ns['LAYER'],c.LAYER)
        self.assertFalse({'clear','scope','publish','run','main'}.intersection(ns))
        for line in s.splitlines():
            if "cmd('resize2fs'" in line or "cmd('e2fsck','-fp'" in line:
                self.assertIn("'trial'",line)
                self.assertIn('cwd=d',line)
        for token in ['mkfs','rmtree','grub-install','--force','reboot','--lazy']:
            self.assertNotIn(token,s)
