from tests.fixtures import scratch
import io
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from lab import build, home_check
from scripts import desktop_status, jammy_daily_host as host
from scripts.collect import digest
from trial import jammy_daily_build as field


class DailyTests(unittest.TestCase):
    def test_desktop_and_radio(self):
        stub = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                b'    /bin/busybox reboot -f\n Returning to firmware.')
        cfg = dict(home_check.SPEC,bytes=1234,sha256='0'*64)
        with patch.object(field.old.ram.native,'core',return_value=(stub,{})):
            entry, files = field.parts(cfg,b'')
            _, previous = field.old.parts(dict(cfg,volume='',capacity=0),b'')
        self.assertNotIn('shutdown',files)
        self.assertIn(b'grep -qw kirin_daily',entry)
        src = files[field.KEY][1]
        for name in ('radio.py','payload/usr/local/bin/wifi',
                     'payload/etc/xdg/autostart/kirin-wifi.desktop'):
            self.assertEqual(files[name],previous[name])
        for item in (b'losetup',b'posix_fallocate',b'desktop.img',b'recovered-',b'populate(',
                     b'--force',b'--lazy',b'0x20000000',b'one-use',b'dummy-virt'):
            self.assertNotIn(item,src)
        for item in (b'AutomaticLoginEnable=False',b'os.execve(\'/sbin/init\'',b'protect()',b'load(data)',
                     b'guard[\'check_layout\']',b'.kirin-jammy-home-v1',b'os.ST_NODEV',
                     b"previous = account()", b"encrypted else",b"st.st_nlink == 1",b"'noresume'"):
            self.assertIn(item,src+files['layout.py'][1])
        self.assertIn(b"['/','overlay']",files['payload/usr/local/lib/kirin/lease'][1])
        self.assertIn(b"guard['check_layout'](cfg)",field.STOP)
        self.assertNotIn(b'reboot(',field.STOP)
        self.assertIn(b'Before=systemd-user-sessions.service',field.HOME_UNIT)

    def test_readback_is_bounded(self):
        script = desktop_status.guarded()
        self.assertIn("folder/'desktop.recovered-02'",script)
        self.assertIn("'/sbin/e2fsck','-fn'",script)
        self.assertIn('<=4194304',script)
        self.assertNotIn('posix_fallocate',script)
        self.assertNotIn("open('r+b')",script)
        self.assertEqual(desktop_status.row(b'KIRIN-LOG 2 8\n','LOG','scope tags'),{'scope':2,'tags':8})
        with self.assertRaises(ValueError):
            desktop_status.row(b'KIRIN-LOG 2\nKIRIN-LOG 3\n','LOG','scope')

    def test_menu_rejects_unknown_inputs(self):
        with self.assertRaises((ValueError,RuntimeError)):
            host.menus(b'menuentry '*13)

    def test_archive_before_retirement_and_safe_fallback(self):
        with scratch(build.LAB.parent/'references') as tmp:
            root = Path(tmp)
            (root/'grub').mkdir()
            menu = root/'grub/custom.cfg'
            addon = root/'kirin-daily.gz'
            old = b'menuentry old\n'*13
            fallback = b'menuentry /kirin-retry.gz\nmenuentry /kirin-reserve.gz\n#'+b' '*90
            new = fallback.replace(b'retry',b'daily')
            image = b'new desktop'*170
            menu.write_bytes(old)
            retired = {name:digest(name.encode()) for name in host.backup.RETIRE}
            for name in retired:
                (root/name).write_bytes(name.encode())
            keep = {'kirin-'+k+'.gz':digest(b'shared') for k in ('reserve','retry','ubuntu-net')}
            for name in keep:
                (root/name).write_bytes(b'shared')
            def desc(data):
                return dict(size=len(data),sha256=digest(data))
            info = dict(before=desc(old),menu=desc(new),image=desc(image),keep=keep,retired=retired,
                        fallback=fallback.decode(),fallback_sha=digest(fallback))
            code = host.host.remote_program('jammy-daily').split('if __name__')[0]
            code = code.replace('/boot',root.as_posix()).replace('/sys/class/power_supply',root.as_posix())
            (root/'mains').mkdir()
            (root/'mains/online').write_text('1')
            ns = {}
            exec(code.replace("190000000<image","1000<image"),ns)
            os = ns['os']
            ns.update(checked_stock=lambda _:None,check_menu=lambda _:None,sync_directory=lambda _:None,
                      print=lambda *a,**kw:None,
                      os=SimpleNamespace(path=os.path,fdopen=os.fdopen,link=os.link,
                                         fsync=os.fsync,unlink=os.unlink,replace=os.replace,
                                         statvfs=lambda _:SimpleNamespace(f_bavail=1<<30,f_frsize=1)))
            def apply(mode, data=b''):
                ns['apply'](mode,info,io.BytesIO(data))
            with self.assertRaises(ValueError):
                apply('install',image+new)
            original = root/'kirin-close.gz'
            original.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                apply('compact')
            self.assertEqual(menu.read_bytes(),old)
            self.assertTrue(all((root/k).exists() for k in retired))
            original.write_bytes(original.name.encode())
            apply('compact')
            apply('fallback')
            self.assertTrue(all(not (root/k).exists() for k in retired))
            with self.assertRaises(ValueError):
                apply('install',image+new[:-1])
            self.assertEqual(menu.read_bytes(),fallback)
            self.assertFalse(addon.exists())
            apply('install',image+new)
            apply('verify')
            self.assertEqual(menu.read_bytes(),new)
            with self.assertRaises(ValueError):
                apply('install',image+new)
            apply('remove')
            apply('fallback')
            self.assertEqual(menu.read_bytes(),fallback)
            self.assertFalse(addon.exists())
            for name in keep:
                self.assertEqual((root/name).read_bytes(),b'shared')
