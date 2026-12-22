import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import trial_host as host
from trial import boot_files as boot
from trial.build import FLAGS, TERMINAL_FLAGS


class TrialChecks(unittest.TestCase):
    def test_real_ethernet_requires_driver_and_usb_product(self):
        from trial.terminal_init import wired_candidate
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            device = root / 'interface'
            (device/'driver').mkdir(parents=True)
            def match(driver):
                with patch.object(Path,'resolve',return_value=Path(driver)):
                    return wired_candidate(device)
            self.assertFalse(match('r8152'))
            (root/'idVendor').write_text('0bda\n')
            (root/'idProduct').write_text('8156\n')
            self.assertFalse(match('r8152'))
            (root/'idProduct').write_text('8153\n')
            self.assertTrue(match('r8152'))
            self.assertFalse(match('virtio_net'))
            self.assertFalse(match('rndis_host'))

    def test_keyboard_handlers_including_first_field(self):
        from trial.terminal_init import count_keyboard_handlers
        self.assertEqual(count_keyboard_handlers([
            'H: Handlers=kbd event1 leds\n', 'H: Handlers=sysrq kbd event2\n',
            'H: Handlers=mouse0 event3\n', 'N: Name=keyboard kbd\n', 'H: Handlers=kbd2 event4'
        ]), 2)

    def test_lan_keeps_original_entry_and_can_remove(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(boot, 'checked_stock'), \
                patch.object(boot, 'sync_directory'), patch.object(boot, 'check_menu'), \
                patch.object(boot, 'IMAGE', Path(folder)/'image'), patch.object(boot,'MENU',Path(folder)/'menu'), \
                patch.object(boot, 'LAN', Path(folder)/'lan'), patch.object(boot.os,'statvfs',create=True) as space:
            space.return_value.f_bavail = 1_000_000
            space.return_value.f_frsize = 4096
            original, addition = b'm' * 640, b't' * 429
            boot.MENU.write_bytes(original)
            boot.IMAGE.write_bytes(b'first')
            image = b'i' * 10_000_001

            def item(raw):
                return {'size':len(raw),'sha256':host.collect.digest(raw)}
            spec = {'offline':{'menu':item(original),'image':item(b'first')},
                    'menu':item(original+addition), 'image':item(image)}
            with self.assertRaises(ValueError):
                boot.apply('install',spec,io.BytesIO(image + original))
            self.assertFalse(boot.LAN.exists())
            self.assertEqual(boot.MENU.read_bytes(),original)
            boot.apply('install',spec,io.BytesIO(image + original + addition))
            self.assertEqual(boot.MENU.read_bytes(),original + addition)
            boot.apply('verify',spec,None)
            boot.apply('remove',spec,None)
            self.assertEqual(boot.MENU.read_bytes(),original)
            self.assertEqual(boot.IMAGE.read_bytes(),b'first')
            self.assertFalse(boot.LAN.exists())

    def test_battery_restart_only_on_wired_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                host.restart_once(lambda _:b'KIRIN-SYSTEM-READY',Path(folder),'wired')
            def ready(_):
                return b'KIRIN-BATTERY\nKIRIN-SYSTEM-READY'
            with self.assertRaises(ValueError):
                host.restart_once(ready,Path(folder),'terminal')
            host.restart_once(ready,Path(folder),'wired')
            with self.assertRaises(FileExistsError):
                host.restart_once(ready,Path(folder),'wired')

    def test_dns_hook_uses_numeric_ipv4_only(self):
        from trial.dns import resolvers
        self.assertEqual(resolvers('127.0.0.1 abc 192.0.2.1 0.0.0.0 ::1'), 'nameserver 192.0.2.1\n')

    def test_options(self):
        self.assertIn("noresume", FLAGS.split())
        self.assertIn("root=/dev/ram0", FLAGS.split())
        self.assertNotRegex(FLAGS, r"resume=|fsck.mode=force|root=UUID")
        self.assertEqual(TERMINAL_FLAGS.split(), FLAGS.split() + ['kirin_terminal'])

    def test_return_requires_confirmed_uos(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                host.verify_return(lambda _: b'login\n', Path(folder))
            self.assertFalse(list(Path(folder).iterdir()))
            host.verify_return(lambda _: b'KIRIN-UOS-OK 15\n', Path(folder))
            self.assertEqual(len(list(Path(folder).glob('returned-*.json'))), 1)

    def test_unpinned_source_refused(self):
        with self.assertRaisesRegex(ValueError, 'unexpected menu'):
            host.trial_menu({host.boot.MENU: b'other'})

    def test_restart_once_even_if_ssh_drops(self):
        requests = []

        def run(cmd):
            if cmd.startswith(host.boot.SUDO):
                requests.append(cmd)
                raise ConnectionError()
            return b'KIRIN-AC\nKIRIN-SYSTEM-READY\n'

        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                host.restart_once(lambda _: b'', Path(folder))
            with self.assertRaises(ConnectionError):
                host.restart_once(run, Path(folder))
            with self.assertRaises(FileExistsError):
                host.restart_once(run, Path(folder))
            self.assertEqual(requests, [host.boot.SUDO + '-- /bin/systemctl reboot'])

    @patch.object(boot, 'sync_directory')
    def test_boot_files_fail_closed(self, sync):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "item"
            value = b'nonsecret-test-fixture'
            digest = host.collect.digest(value)
            with self.assertRaisesRegex(ValueError, 'short input'):
                boot.add_file(p, len(value), digest, io.BytesIO(b''))
            self.assertFalse(p.exists())
            with self.assertRaisesRegex(ValueError, 'bad staged bytes'):
                boot.add_file(p, len(value), 'a' * 64, io.BytesIO(value))
            self.assertFalse(p.exists())
            p.write_bytes(b'existing')
            with self.assertRaises(FileExistsError):
                boot.add_file(p, len(value), digest, io.BytesIO(value))
            self.assertEqual(p.read_bytes(), b'existing')
            with self.assertRaisesRegex(ValueError, 'refuse to remove'):
                boot.remove_exact(p, digest)

    def test_rollback_on_menu_failure(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(boot,'checked_stock'), \
                patch.object(boot,'sync_directory'), patch.object(boot,'check_menu',side_effect=ValueError("syntax")), \
                patch.object(boot,'IMAGE',Path(folder)/'image'), patch.object(boot,'MENU',Path(folder)/'menu'), \
                patch.object(boot.os,'statvfs',create=True) as space:
            space.return_value.f_bavail = 1_000_000
            space.return_value.f_frsize = 4096
            image, menu = b'a' * 10_000_001, b'b' * 512
            spec = {k:{'size':len(v), 'sha256':host.collect.digest(v)} for k,v in
                    [('image',image),('menu',menu)]}
            with self.assertRaisesRegex(ValueError, 'syntax'):
                boot.apply('install',spec,io.BytesIO(image + menu))
            self.assertEqual(list(Path(folder).iterdir()), [])
