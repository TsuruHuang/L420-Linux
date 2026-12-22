from tests.fixtures import scratch
import io
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from lab import home_check, build
from scripts import jammy_close_host as host, jammy_close_volume as volume
from scripts.collect import digest
from trial import jammy_close_build as field


class GuardedTests(unittest.TestCase):
    def test_supervisor(self):
        stub=(b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
              b'    /bin/busybox reboot -f\n Returning to firmware.')
        with patch.object(field.old.ram.native,'core',return_value=(stub,{})):
            cfg=dict(home_check.SPEC,bytes=1234,sha256='0'*64,capacity=8<<30,volume='fixture')
            _,files=field.parts(cfg,b'')
        src=files[field.KEY][1]
        self.assertNotIn('shutdown',files)
        for needle in (b'populate(',b'create_password',b'mkfs',b'desktop.img',b'lab-check',b'dummy-virt',
                       b'before-recovery',b'--lazy',b'--force'):
            self.assertNotIn(needle,src)
        for needle in (b'desktop.recovered-02',b'check(not is_new()',b'reserve_home(image',b"'kirin_close'",
                       b"guard['check_layout']",b'os.waitpid(worker,0)',b'os.waitpid(child,0)'):
            self.assertIn(needle,src)
        close=src[src.index(b'def close_disk'):src.index(b'def boot()')]
        order=[close.index(token) for token in (b"'umount',str(root)",b'detach(',b'verify_file(detached=True)',
               b'reserve_home(',b'verify_file()',b"'e2fsck','-fn'",b"'umount',str(holder)",b'check_layout')]
        self.assertEqual(order,sorted(order))

    def test_new_file_only(self):
        for mode in [False,True]:
            s=volume.program(mode)
            self.assertEqual('os.posix_fallocate' in s,mode)
            self.assertIn('require(not journal(dst)',s)
            self.assertNotIn('os.replace',s)
            self.assertNotIn('src.open(',s)
            self.assertNotIn('journal_only',s)

    def test_menu(self):
        with scratch(build.LAB.parent/'references') as name:
            folder=Path(name)
            (folder/'grub').mkdir()
            menu=folder/'grub/custom.cfg'
            old=b'menuentry previous\n'*12+b'#'+b' '*16700+b'\n'
            new=old+b'menuentry guarded /kirin-close.gz\n#'+b' '*1400+b'\n'
            image=b'fixture'*350
            menu.write_bytes(old)
            def desc(data):
                return dict(size=len(data),sha256=digest(data))
            info=dict(before=desc(old),menu=desc(new),image=desc(image),keep={})
            code=host.host.remote_program('jammy-close').split('if __name__')[0]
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
            addon=folder/'kirin-close.gz'
            self.assertFalse(addon.exists())
            apply('install',info,io.BytesIO(image+new))
            apply('verify',info,io.BytesIO())
            self.assertEqual(menu.read_bytes(),new)
            with self.assertRaises(ValueError):
                apply('install',info,io.BytesIO(image+new))
            apply('remove',info,io.BytesIO())
            self.assertEqual(menu.read_bytes(),old)
            self.assertFalse(addon.exists())
