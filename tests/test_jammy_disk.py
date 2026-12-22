from tests.fixtures import scratch
import io
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab import home_check
from scripts import jammy_disk_host as host
from trial import jammy_disk_build as field


class DiskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        entry = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                 b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(field.ram.native,'core',return_value=(entry,{})):
            cfg=dict(home_check.SPEC,bytes=1234,sha256='0'*64,capacity=8<<30,volume='fixture')
            cls.entry,cls.files=field.parts(cfg,b'')
            cls.src=cls.files[field.KEY][1]

    def test_new_only(self):
        self.assertIn(b"set(os.listdir(root)) == {'lost+found'}",self.src)
        self.assertIn(b".kirin-jammy-v1/desktop.img",self.src)
        self.assertIn(b'not enrolled or incomplete install',self.src)
        self.assertIn(b'check(is_new()==new',self.src)
        for denied in (b'.kirin-ubuntu-v1',b'mke2fs',b'mkfs',b'labuser',b'mock-reconnected',b'AutomaticLoginEnable=True'):
            self.assertNotIn(denied,self.src)
        self.assertIn(b'AutomaticLoginEnable=False',self.src)
        self.assertIn(b'kirin_jammy_login',self.entry)
        self.assertIn(b'noresume',field.FLAGS.encode())
        self.assertTrue(self.files['shutdown'][1].endswith(self.src))
        self.assertIn(b"'/','ext4'",self.files['payload/usr/local/lib/kirin/lease'][1])
        self.assertIn(b"'-Dnl80211','-iwlan0'",self.files['radio.py'][1])

    def test_host_restrictions(self):
        self.assertRaises(ValueError,host.menu,b'menuentry '*11)
        code=host.provision()
        for guard in ('os.O_EXCL','os.O_NOFOLLOW','os.posix_fallocate','verify(temp,info)',
                      'os.link','os.fsync','inspect()==cfg','errors_count'):
            self.assertIn(guard,code)
        for bad in ('mke2fs','mkfs','os.replace','systemctl','reboot','/dev/loop'):
            self.assertNotIn(bad,code)
        menu=host.host.remote_program('jammy-disk')
        self.assertIn("data.count(b'menuentry ')==12",menu)
        self.assertIn('kirin-disk.gz',menu)
        self.assertNotIn('reboot',menu)

    def test_transfer_bounds(self):
        ns={}
        exec(host.provision().split('def verify(path,info):')[0],ns)
        restore=ns['restore_blocks']
        blk=(1).to_bytes(4,'big')+b'x'*65536
        buf=io.BytesIO()
        restore(buf,blk)
        self.assertEqual(buf.getvalue(),bytes(65536)+b'x'*65536)
        for data in (b'',blk[:-1],blk*2,(ns['count']//65536).to_bytes(4,'big')+blk[4:]):
            with self.assertRaises(ValueError):
                restore(io.BytesIO(),data)

    def test_append_verify_rollback(self):
        # Exercise the exact sender framing and file transitions in a fake boot
        # directory. The real target additionally checks permissions and GRUB.
        from lab import build
        from scripts.collect import digest
        with scratch(build.LAB.parent/'references') as name:
            folder=Path(name)
            (folder/'grub').mkdir()
            menu=folder/'grub/custom.cfg'
            old=b'menuentry previous\n'*11+b'#'+b' '*15300+b'\n'
            new=old+b'menuentry desktop /kirin-disk.gz\n#'+b' '*1400+b'\n'
            image=b'fixture'*350
            menu.write_bytes(old)
            def desc(data):
                return dict(size=len(data),sha256=digest(data))
            info=dict(before=desc(old),menu=desc(new),image=desc(image),keep={})
            code=host.host.remote_program('jammy-disk').split('if __name__')[0]
            ns={}
            exec(code.replace('/boot',folder.as_posix()),ns)
            self.assertEqual(ns['MENU'],menu)
            ns.update(checked_stock=lambda _:None,check_menu=lambda _:None,sync_directory=lambda _:None,
                      print=lambda *a,**kw:None,
                      os=SimpleNamespace(path=ns['os'].path,fdopen=ns['os'].fdopen,link=ns['os'].link,
                                         fsync=ns['os'].fsync,unlink=ns['os'].unlink,replace=ns['os'].replace,
                                         statvfs=lambda _:SimpleNamespace(f_bavail=1<<30,f_frsize=1)))
            apply=ns['apply']
            with self.assertRaises(ValueError):
                apply('install',info,io.BytesIO(image+new[:-1]))
            self.assertEqual(menu.read_bytes(),old)
            addon=folder/'kirin-disk.gz'
            self.assertFalse(addon.exists())
            apply('install',info,io.BytesIO(image+new))
            apply('verify',info,io.BytesIO())
            self.assertEqual(menu.read_bytes(),new)
            with self.assertRaises(ValueError):
                apply('install',info,io.BytesIO(image+new))
            apply('remove',info,io.BytesIO())
            self.assertEqual(menu.read_bytes(),old)
            self.assertFalse(addon.exists())
