import io
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from scripts import panel_host, trial_host as host
from trial import panel, panel_build


def item(data):
    return dict(size=len(data), sha256=host.collect.digest(data))


class PanelChecks(unittest.TestCase):
    def test_guard(self):
        flags = panel_build.FLAGS.split()
        mounts = [['tmpfs', '/', 'tmpfs'], ['devtmpfs', '/dev', 'devtmpfs']]
        panel.guard(flags, mounts, ['header'])
        for more in ('kirin_home', 'kirin_system', 'kirin_remote', 'kirin_ethernet',
                     'resume=/dev/x', 'root=/dev/x', 'rdinit=/system-init', 'fsck.mode=force'):
            with self.assertRaises(RuntimeError):
                panel.guard(flags+[more], mounts, ['header'])
        for m, s in [(mounts, ['header', 'active']), (mounts+[['/dev/x', '/data', 'ext4']], ['header'])]:
            with self.assertRaises(RuntimeError):
                panel.guard(flags, m, s)

    def test_input_roles(self):
        for role in ('KEYBOARD', 'TOUCHPAD'):
            self.assertEqual(panel.input_roles('ID_INPUT=1\nID_INPUT_'+role+'=1\n'), [role])
        for flags in ('ID_INPUT=1\nID_INPUT_MOUSE=1', 'ID_INPUT=1\nID_INPUT_KEY=1',
                      'ID_INPUT_KEYBOARD=1', 'ID_INPUT=1\nID_INPUT_TOUCHSCREEN=1'):
            self.assertFalse(panel.input_roles(flags))

    def test_menu_prefix(self):
        first = (b'menuentry \'Ubuntu 24.04 Terminal\' \'kirin-ram\' {\n linux /v '+
                 panel_build.TERMINAL_FLAGS.encode()+b'\n initrd /kirin-ubuntu-ram.gz\n}\n')
        old = first+b'menuentry System\n'
        menu = panel_host.extend(old, first)
        self.assertTrue(menu.startswith(old))
        self.assertEqual(menu.count(b'/kirin-panel.gz'), 1)
        self.assertNotIn(b'kirin-system', menu[len(old):])
        for wrong in (first+b'kirin_home', first.replace(b'kirin_terminal', b'kirin_system')):
            with self.assertRaises(ValueError):
                panel_host.extend(wrong, wrong)

    def test_panel_only_round_trip(self):
        remote = {'__name__': 'test'}
        code = host.remote_program('panel')
        self.assertLess(len(shlex.quote(code)), 7600)
        exec(compile(code, 'panel', 'exec'), remote)
        with tempfile.TemporaryDirectory(dir=host.BASE) as tmp:
            root = Path(tmp)

            def put(name, value):
                remote[name] = root/name
                (root/name).write_bytes(value)
                return item(value)

            before = b'menuentry System\n'*15
            menu = before+b'menuentry Ubuntu 24.04 Panel Test\n kirin_panel rdinit=/panel-init\n initrd /kirin-ubuntu-ram.gz /kirin-panel.gz\n'
            image = b'i'*2048
            spec = dict(offline=dict(image=put('IMAGE', b'ram')), network_image=put('NETWORK', b'net'),
                        previous_lan=put('LAN', b'lan')['sha256'], linked_menu=put('MENU', before),
                        home_image=put('kirin-home.gz', b'home'), linked_image=put('kirin-system.gz', b'linked'),
                        image=item(image), menu=item(menu))
            remote.update(checked_stock=lambda s: None, check_menu=lambda f: None,
                          sync_directory=lambda p: None, Path=lambda name: root/Path(name).name)
            apply = remote['apply']
            extra = root/'kirin-panel.gz'
            with patch.object(remote['os'], 'statvfs', create=True) as space:
                space.return_value.f_frsize = 4096
                space.return_value.f_bavail = 20
                with self.assertRaises(ValueError):
                    apply('install', spec, io.BytesIO(image+menu))
                space.return_value.f_bavail = 1_000_000
                for data in (image[:-1], image+menu+b'x', image+menu[:-1]):
                    with self.assertRaises(ValueError):
                        apply('install', spec, io.BytesIO(data))
                    self.assertFalse(extra.exists())
                    self.assertEqual(remote['MENU'].read_bytes(), before)
                apply('install', spec, io.BytesIO(image+menu))
                apply('verify', spec, None)
                kms = menu.replace(b'Panel Test', b'Panel KMS').replace(
                    b' /kirin-panel.gz\n', b' /kirin-panel.gz /kirin-panel-kms.gz\n')
                data = b'k'*3000
                update = dict(spec, panel_image=item(image), panel_menu=item(menu), image=item(data), menu=item(kms))
                with self.assertRaises(ValueError):
                    changed = kms.replace(b'System', b'Edited')
                    apply('install', dict(update, menu=item(changed)), io.BytesIO(data+changed))
                apply('install', update, io.BytesIO(data+kms))
                apply('verify', update, None)
                self.assertEqual(remote['MENU'].read_bytes(), kms)
                self.assertEqual(extra.read_bytes(), image)
                with self.assertRaises(ValueError):
                    apply('remove', spec, None)
                apply('remove', update, None)
                self.assertEqual(remote['MENU'].read_bytes(), menu)
                self.assertFalse((root/'kirin-panel-kms.gz').exists())
                with self.assertRaises(ValueError):
                    apply('install', spec, io.BytesIO(image+menu))
                for path in (extra, remote['MENU'], remote['kirin-system.gz'], remote['kirin-home.gz'],
                             remote['NETWORK'], remote['LAN'], remote['IMAGE']):
                    data = path.read_bytes()
                    path.write_bytes(b'changed')
                    with self.assertRaises(ValueError):
                        apply('remove', spec, None)
                    path.write_bytes(data)
                apply('remove', spec, None)
                self.assertEqual(remote['MENU'].read_bytes(), before)
                self.assertFalse(extra.exists())
                self.assertEqual(remote['kirin-system.gz'].read_bytes(), b'linked')
