import io
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from scripts import desktop_host as desk, trial_host as host
from trial import desktop_build as build


def item(raw):
    return dict(size=len(raw), sha256=host.collect.digest(raw))


def example():
    return (b'x'*6810 + b"menuentry 'Ubuntu 24.04 Panel KMS' 'kirin-panel' {\n linux /v " +
            build.panel_build.FLAGS.encode() +
            b'\n initrd /kirin-ubuntu-ram.gz /kirin-panel.gz /kirin-panel-kms.gz\n}\n')


class Desktop(unittest.TestCase):
    def test_template(self):
        old = example()
        new = desk.extend(old)
        self.assertEqual(new[:len(old)], old)
        self.assertIn(build.FLAGS.encode(), new[len(old):])
        self.assertNotIn(b'kirin_remote', new)
        for bad in (b'kirin_system', b'kirin_home', b'kirin_ethernet', b'resume=bad', b'kirin_remote'):
            with self.assertRaises(ValueError):
                desk.extend(old.replace(b'/v ', b'/v '+bad+b' '))
        self.assertIn(b'--exclude=usr/sbin', build.entry())
        self.assertIn(b'--exclude=etc/kirin/authorized_keys', build.entry())
        self.assertNotIn(b'lab.py', build.entry())

    def test_bundle_and_menu(self):
        root = ET.parse(build.HERE/'desk.jwmrc').getroot()
        self.assertEqual({k.get('key') for k in root.findall('Key') if k.get('mask') == 'CA'},
                         {'n','w','q','t'})
        for name in build.FILES:
            if name.endswith('.py'):
                compile((build.HERE/name).read_bytes(), name, 'exec')
        with self.assertRaises(ValueError):
            build.addon({})

    def test_large_menu_add_verify_remove(self):
        remote = {'__name__':'test'}
        code = host.remote_program('desktop')
        self.assertLess(len(shlex.quote(code)), 7600)
        self.assertIn('len(new) < 12288', code)
        self.assertNotIn('len(new) < 12288', host.remote_program('kms'))
        exec(compile(code, 'desktop', 'exec'), remote)
        with tempfile.TemporaryDirectory(dir=host.BASE) as tmp:
            folder = Path(tmp)
            def put(name, value):
                remote[name] = folder/name
                remote[name].write_bytes(value)
                return item(value)
            old = example()
            new = desk.extend(old)
            image = b'd'*1000001
            spec = dict(offline=dict(image=put('IMAGE', b'ram')), previous_lan=put('LAN', b'lan')['sha256'],
                        network_image=put('NETWORK', b'net'), home_image=put('kirin-home.gz', b'home'),
                        linked_image=put('kirin-system.gz', b'system'), panel_image=put('kirin-panel.gz', b'panel'),
                        kms_image=put('kirin-panel-kms.gz', b'kms'), kms_menu=put('MENU', old),
                        menu=item(new), image=item(image))
            remote.update(checked_stock=lambda s: None, check_menu=lambda f: None,
                          sync_directory=lambda p: None, Path=lambda n: folder/Path(n).name)
            apply = remote['apply']
            extra = folder/'kirin-desktop.gz'
            with patch.object(remote['os'], 'statvfs', create=True) as fs:
                fs.return_value.f_frsize = 4096
                fs.return_value.f_bavail = 1000000
                for data in (image[:-1], image+new+b'!', image+new[1:]):
                    with self.assertRaises(ValueError):
                        apply('install', spec, io.BytesIO(data))
                    self.assertEqual(remote['MENU'].read_bytes(), old)
                    self.assertFalse(extra.exists())
                apply('install', spec, io.BytesIO(image+new))
                apply('verify', spec, None)
                with self.assertRaises(ValueError):
                    apply('install', spec, io.BytesIO(image+new))
                for path in folder.iterdir():
                    saved = path.read_bytes()
                    path.write_bytes(b'changed')
                    with self.assertRaises(ValueError):
                        apply('remove', spec, None)
                    path.write_bytes(saved)
                apply('remove', spec, None)
                self.assertFalse(extra.exists())
                self.assertEqual(remote['MENU'].read_bytes(), old)
