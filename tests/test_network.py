import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import collect, network_client, open_ubuntu, trial_host, vendor_radio
from trial import boot_files as boot, network, network_build as net


class NetworkTests(unittest.TestCase):
    def test_launcher_reuses_only_paired_connection(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(network_client,'DIR',Path(folder)), \
                patch.object(network_client,'main',return_value=0) as entry, \
                patch('builtins.input',return_value=''), patch('builtins.print'):
            addr='192.0.2.42'
            (Path(folder)/'last-ubuntu.txt').write_text(addr)
            self.assertEqual(open_ubuntu.open_terminal(),0)
            entry.assert_not_called()
            (Path(folder)/('host-'+addr)).touch()
            self.assertEqual(open_ubuntu.open_terminal(),0)
            entry.assert_called_once_with([addr,'shell'])
            entry.reset_mock()
            entry.return_value=255
            open_ubuntu.open_terminal()
            entry.assert_called_once_with([addr,'shell'])

    @unittest.skipUnless(os.name=='nt','Windows client only')
    def test_key_restricted_before_use(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sample'
            network_client.write_private_key(path,b'sample')
            self.assertEqual(path.read_bytes(),b'sample')
            with self.assertRaises(FileExistsError):
                network_client.write_private_key(path,b'new')
            self.assertEqual(path.read_bytes(),b'sample')

    def test_remote_entrypoints_and_windows_size(self):
        import shlex
        for profile in trial_host.MARKERS:
            text = trial_host.remote_program(profile)
            self.assertLess(len(shlex.quote(text)),7600)
            module = {'__name__':'test'}
            exec(compile(text,'remote','exec'),module)
            refresh = profile in ('network2','system2','guard','managed','compare','warm','link','linked')
            self.assertEqual(module['apply'].__name__, 'refresh' if refresh else 'apply')
            if not refresh:
                self.assertNotIn('refresh(',text)
            if profile in ('system2','guard','managed','compare','warm','link','linked'):
                self.assertEqual(module['NETWORK'],Path('/boot/kirin-system.gz'))
                self.assertIn('digest(Path("/boot/kirin-home.gz"))',text)
                self.assertIn('digest(Path("/boot/kirin-ubuntu-net.gz"))',text)

    def test_late_address(self):
        with patch.object(network, 'Path') as paths, patch.object(network,'address') as address, \
                patch.object(network,'serve') as serve, patch.object(network.time,'sleep'):
            paths.return_value.__truediv__.return_value.__truediv__.return_value.resolve.return_value.name='r8152'
            address.side_effect=[None, None, 'ready']
            network.wired('eth0',4)
            serve.assert_called_once_with('eth0')
            serve.reset_mock()
            address.side_effect=[None, None]
            network.wired('eth0',2)
            serve.assert_not_called()

    def test_vendor_allowlist(self):
        self.assertEqual(set(net.records('hi1105.json')['files']),set(vendor_radio.NAMES))
        self.assertEqual(len(vendor_radio.NAMES),8)
        self.assertTrue(all(n.startswith(vendor_radio.PREFIX) or n==vendor_radio.CFG
                            for n in vendor_radio.NAMES))

    def test_trial_flags(self):
        self.assertEqual(net.FLAGS.split()[-2:],['kirin_remote','rdinit=/network-init'])
        self.assertIn('noresume',net.FLAGS.split())
        self.assertNotIn('kirin_qemu',net.FLAGS)

    def test_roundtrip_and_wrong_prior_menu(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(boot,'checked_stock'), \
                patch.object(boot,'sync_directory'),patch.object(boot,'check_menu'), \
                patch.object(boot,'IMAGE',Path(folder)/'ram'), patch.object(boot,'LAN',Path(folder)/'lan'), \
                patch.object(boot,'MENU',Path(folder)/'menu'),patch.object(boot,'NETWORK',Path(folder)/'net'), \
                patch.object(boot.os,'statvfs',create=True) as space:
            space.return_value.f_bavail=1_000_000
            space.return_value.f_frsize=4096
            def rec(data):
                return {'sha256':collect.digest(data),'size':len(data)}
            offline=b'Terminal\n'*40
            old=offline+b'Ubuntu 24.04 Ethernet\nkirin_ethernet\n/kirin-ubuntu-lan.gz\n'
            new=offline+b'Ubuntu 24.04 Network\nkirin_ethernet kirin_remote rdinit=/network-init\n/kirin-ubuntu-net.gz\n'
            boot.MENU.write_bytes(old)
            boot.LAN.write_bytes(b'lan')
            boot.IMAGE.write_bytes(b'ram')
            img=b'i'*10_000_005
            spec={'image':rec(img),'menu':rec(new),'previous_lan':collect.digest(b'lan'),
                  'offline':{'image':rec(b'ram'),'menu':rec(old)}}
            with self.assertRaises(ValueError):
                boot.apply('install',spec,io.BytesIO(img + new[1:]))
            self.assertFalse(boot.NETWORK.exists())
            self.assertEqual(boot.MENU.read_bytes(),old)
            boot.apply('install',spec,io.BytesIO(img+new))
            self.assertEqual(boot.MENU.read_bytes(),new)
            replacement=b'j'*10_000_012
            upgrade=dict(spec,previous_net=rec(img),image=rec(replacement))
            with self.assertRaises(ValueError):
                boot.apply('install',upgrade,io.BytesIO(replacement[:-1]))
            self.assertEqual(boot.NETWORK.read_bytes(),img)
            boot.apply('install',upgrade,io.BytesIO(replacement))
            boot.apply('verify',upgrade,None)
            self.assertEqual(boot.NETWORK.read_bytes(),replacement)
            self.assertEqual(boot.MENU.read_bytes(),new)
            with self.assertRaises(ValueError):
                boot.apply('install',upgrade,io.BytesIO(replacement))
            with self.assertRaises(ValueError):
                boot.apply('remove',upgrade,io.BytesIO(img+b'bad'))
            self.assertEqual(boot.NETWORK.read_bytes(),replacement)
            boot.apply('remove',upgrade,io.BytesIO(img))
            self.assertEqual(boot.NETWORK.read_bytes(),img)
            self.assertEqual(boot.MENU.read_bytes(),new)
            boot.LAN.write_bytes(b'other')
            with self.assertRaises(ValueError):
                boot.apply('remove',spec,None)
            boot.LAN.write_bytes(b'lan')
            boot.apply('remove',spec,None)
            self.assertEqual(boot.MENU.read_bytes(),old)
            self.assertEqual(boot.IMAGE.read_bytes(),b'ram')
            self.assertFalse(boot.NETWORK.exists())
