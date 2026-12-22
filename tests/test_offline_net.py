from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from lab.remote import bundle
from scripts import offline_net


class OfflineNetworkTests(unittest.TestCase):
    def test_bundle_and_tampering(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(offline_net,'CACHE',Path(temp)):
            data = b'fixture'
            path = Path(temp)/'wireless_arm64.deb'
            path.write_bytes(data)
            rec = {'Filename':'pool/main/test/'+path.name, 'Size':str(len(data)),
                   'SHA256':sha256(data).hexdigest()}
            manifest = {'packages':{'wireless':rec}}
            offline_net.verify(path,rec)
            payload = bundle(manifest)
            self.assertEqual(payload,bundle(manifest))
            with tarfile.open(fileobj=BytesIO(payload)) as files:
                self.assertEqual(files.getnames(),['wireless.deb','SHA256SUMS'])
                self.assertEqual(files.extractfile('wireless.deb').read(),data)
                self.assertEqual(files.extractfile('SHA256SUMS').read().decode(),
                                 rec['SHA256']+'  wireless.deb\n')
            path.write_bytes(b'invalid')
            with self.assertRaises(ValueError):
                offline_net.verify(path,rec)
            with self.assertRaises(ValueError):
                bundle(manifest)

    def test_lab_access(self):
        cfg = (Path(__file__).resolve().parents[1]/'trial/ssh-local.conf').read_text()
        for rule in ['AuthenticationMethods publickey','PermitRootLogin no','AllowUsers ubuntu',
                     'PasswordAuthentication no','KbdInteractiveAuthentication no','DisableForwarding yes']:
            self.assertIn(rule,cfg.splitlines())
