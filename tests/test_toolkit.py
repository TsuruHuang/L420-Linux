from tests.fixtures import scratch
import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import vm
from scripts import network_client as client, open_ubuntu, toolkit


class ToolkitTests(unittest.TestCase):
    def test_one_host_only(self):
        addr = '192.168.0.21'
        key = b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20' + bytes(range(32))
        line = f'[{addr}]:2222 ssh-ed25519 '.encode() + base64.b64encode(key)
        expected = 'SHA256:' + base64.b64encode(hashlib.sha256(key).digest()).decode().rstrip('=')
        with patch.object(client.sp,'check_output',return_value=b'# server\n'+line+b'\n'):
            self.assertEqual(client.read_public_identity(addr), (line, expected))
        for bad in (line[:-1], line+b'\n'+line, line.replace(b':2222',b':22'),
                    line.replace(b'.21]',b'.22]'), line.replace(b'ed25519',b'rsa')):
            with self.assertRaises(ValueError):
                client.fingerprint(bad, addr)

    def test_unconfirmed_never_authenticates(self):
        with patch.object(client,'read_public_identity',return_value=(b'untrusted','SHA256:new')), \
                patch.object(client,'identity') as credentials, patch('builtins.print'), \
                patch('builtins.input', return_value=''):
            self.assertEqual(client.main(['192.168.0.21','identify']),0)
            self.assertEqual(client.main(['192.168.0.21','pair']),1)
            with self.assertRaises(ValueError):
                client.main(['192.168.0.21','pair','--fingerprint','SHA256:old'])
            credentials.assert_not_called()

    def test_address_reuse_does_not_confirm_identity(self):
        addr = '192.168.0.21'
        with tempfile.TemporaryDirectory() as d, patch.object(client,'DIR',Path(d)), \
                patch.object(client,'main',side_effect=[255,1]) as entry, \
                patch('builtins.input',return_value='y'), patch('builtins.print'):
            (Path(d)/'last-ubuntu.txt').write_text(addr)
            (Path(d)/('host-'+addr)).touch()
            self.assertEqual(open_ubuntu.open_terminal(),1)
            self.assertEqual([c.args[0] for c in entry.call_args_list], [[addr,'shell'],[addr,'pair']])

    def test_fixture_expansion_is_opt_in(self):
        with scratch(vm.CACHE) as d:
            p=Path(d)/'tools.raw'
            parts=vm.create_disk(p,extra_data_mib=1024)
            self.assertEqual(parts[:4],vm.PARTS[:4])
            self.assertEqual(parts[4],('_dde_data',9,1408))
            self.assertEqual(parts[6],('SWAP',1419,12))
            with self.assertRaises(ValueError):
                vm.fixture(p,p.parent)
            vm.fixture(p,p.parent,extra_data_mib=1024)

    def test_bundle_digest_is_not_shell_code(self):
        for value in ('', 'a'*63,'a'*64+'\n', 'b'*63+';'):
            with self.assertRaises(ValueError):
                toolkit.installer(value)
