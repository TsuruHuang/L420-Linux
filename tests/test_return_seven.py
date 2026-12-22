import unittest
from lab import oem_compat
from scripts import partition_plan as g
from trial import factory_boot, return_seven as merge


class ReturnTests(unittest.TestCase):
    def test_ram_definitions_load_before_accessing_host(self):
        from scripts import return_ram
        for session in (None,'unit-test'):
            code=return_ram.program({'state':{'7':'swap','anchor':42,'media':[1,'hash']}},
                {'data':'data','volume':'root','table':'table'},[],{},session)
            ns={}
            exec(code.split(b'os.environ.clear()')[0],ns)
            for key in ('_maintenance','consolidate','write_access','filesystem','protect'):
                self.assertTrue(callable(ns[key]))
            self.assertEqual(ns['session'],session)

    def test_reset_menu(self):
        a=b'### BEGIN /etc/grub.d/30_os-prober ###\n'
        b=b'### END /etc/grub.d/30_os-prober ###\n'
        norm=factory_boot.menu_template
        self.assertEqual(norm(a+b),norm(a+b'\n'+b))
        for extra in (b'\n\n',b'linux /other\n',b'set default=1\n'):
            self.assertNotEqual(norm(a+b),norm(a+extra+b))

    def test_exact_geometry(self):
        size=510740398080
        parts=[[a*2048,b*2048] for a,b in zip((1,301,1837,27437,39725,466599,478887,417447),
                                               (300,1536,25600,12288,377722,12288,8192,49152))]
        raw=bytearray(oem_compat.headers(parts))
        with self.assertRaises(ValueError):
            merge.joined(raw)
        offset=2*g.B+7*128
        raw[offset+56:offset+128]='KirinUbuntu'.encode('utf-16le').ljust(72,b'\0')
        table=merge.repair_checksums(raw)
        new=merge.joined(table)
        after=g.geometry(new,size//4096)
        self.assertEqual(g.plan(new,size//4096,after,48<<30),parts)
        self.assertEqual(after[:4]+after[5:],parts[:4]+parts[5:7])
        with self.assertRaises(ValueError):
            merge.joined(new)
        for pos,val in ((offset+48,1),(offset,0),(offset+56,5)):
            copy=bytearray(table)
            copy[pos]=val
            with self.assertRaises(ValueError):
                merge.joined(merge.repair_checksums(copy))
        lines=['label: gpt','device: /dev/vda','unit: sectors','sector-size: 4096']
        lines += [f'/dev/vda{n} : start={s//8}, size={l//8}, type=foo' for n,(s,l) in enumerate(parts,1)]
        dump='\n'.join(lines)
        out=merge.merge_script(dump,'/dev/vda',parts)
        self.assertNotIn(b'vda8',out)
        self.assertIn(f'size={after[4][1]//8},'.encode(),out)
        for reject in (dump.replace('4096','512'),dump.replace('vda8','vda7'),dump.split('/dev/vda8')[0]):
            with self.assertRaises(ValueError):
                merge.merge_script(reject,'/dev/vda',parts)
