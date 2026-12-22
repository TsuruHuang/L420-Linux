import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location(
    'peripherals', Path(__file__).resolve().parents[1] / 'probes/partition-peripherals.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class PeripheralTests(unittest.TestCase):
    def test_unknown_is_not_empty(self):
        path = Mock()
        path.stat.side_effect = PermissionError
        self.assertIsNone(probe.present(path))
        with patch.object(probe, 'query', return_value=None):
            self.assertIsNone(probe.readers())
        with patch.object(probe, 'query', return_value='(@ao [],)'):
            self.assertEqual(probe.readers(), 0)
        with patch.object(probe, 'query', return_value="([objectpath '/net/reactivated/Fprint/Device/0'],)"):
            self.assertEqual(probe.readers(), 1)

    def test_wired_only(self):
        with tempfile.TemporaryDirectory() as root:
            tree = Path(root)
            self.assertIsNone(probe.network(tree)['rtl8168_bindings'])
            pci = tree / 'bus/pci/devices'
            pci.mkdir(parents=True)
            self.assertEqual(probe.network(tree)['rtl8168_bindings'], [])
            card = pci / 'example'
            card.mkdir()
            (card / 'vendor').write_text('0x10ec')
            (card / 'device').write_text('0x8168')
            for name in ['eth0', 'enp1s0', 'wlan0', 'p2p0']:
                folder = tree / 'class/net' / name
                folder.mkdir(parents=True)
                (folder / 'operstate').write_text('down')
            with patch.object(probe, 'read', wraps=probe.read) as reads:
                result = probe.network(tree)
                self.assertEqual(result['wired_states'], ['down', 'down'])
                self.assertFalse(any('wlan0' in str(c) or 'p2p0' in str(c) for c in reads.call_args_list))
            self.assertEqual(result['rtl8168_bindings'], ['unbound'])

    def test_usb_no_identity(self):
        with tempfile.TemporaryDirectory() as root:
            tree = Path(root)
            self.assertIsNone(probe.usb(tree))
            folder = tree / 'bus/usb/devices'
            (folder / '1-1').mkdir(parents=True)
            self.assertEqual(probe.usb(tree), [])
