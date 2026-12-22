import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from probes import gnome_appsetup, gnome_apps, gnome_mali, gnome_vk
from scripts import gui_stage, mali_collect


class GuiTrials(unittest.TestCase):
    def test_only_offline_launchers(self):
        self.assertEqual(set(gnome_apps.APPS), {'calc', 'edit', 'fonts', 'chat'})
        source = Path(gnome_apps.__file__).read_text(encoding='utf8')
        self.assertIn("'--net'", source)
        self.assertNotIn('--no-sandbox', source)
        self.assertIn(gnome_appsetup.CHAT[:12], str(gnome_apps.CHAT))
        self.assertIn(gnome_appsetup.CHAT, Path(gui_stage.__file__).read_text())

    def test_parts(self):
        with tempfile.TemporaryDirectory() as root:
            first, second = [Path(root)/name for name in ['one', 'two']]
            first.write_bytes(b'abc')
            second.write_bytes(b'123')
            self.assertEqual(gnome_appsetup.digest([first, second]), hashlib.sha256(b'abc123').hexdigest())
            self.assertNotEqual(gnome_appsetup.digest([first, second]), gnome_appsetup.digest([second, first]))

    def test_egl_terminator(self):
        self.assertEqual(list(gnome_mali.attrs(0x3033, 1)), [0x3033, 1, 0x3038])

    def test_gpu_session(self):
        for probe in (gnome_mali, gnome_vk):
            with patch.object(probe, 'Path') as path, patch.object(probe.subprocess, 'check_output') as kind:
                cmdline = path.return_value.read_text
                for flag, fs, ready, expected in [
                    ('kirin_station', b'ext4', True, True),
                    ('kirin_station', b'ext4', False, False),
                    ('kirin_station', b'tmpfs', True, False),
                    ('kirin_system', b'ext4', True, False),
                    ('kirin_gnome', b'tmpfs', False, True),
                    ('kirin_gnome', b'ext4', True, False),
                ]:
                    cmdline.return_value = flag
                    path.return_value.is_file.return_value = ready
                    kind.return_value = fs
                    self.assertEqual(probe.allowed_session(), expected)

    def test_vk_layout_64(self):
        import ctypes
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            self.skipTest('64-bit Vulkan layout')
        for obj, size in ((gnome_vk.Instance,64), (gnome_vk.Queue,40),
                          (gnome_vk.Device,72), (gnome_vk.Properties,24)):
            self.assertEqual(ctypes.sizeof(obj), size)

    def test_fixed_vendor_files(self):
        compile(mali_collect.REMOTE, 'uos', 'exec')
        self.assertEqual(len(mali_collect.FILES), 4)
        for names in [[], ['../x'], ['libmali.so.0.23.0']*2, list(mali_collect.FILES)]:
            raw = io.BytesIO()
            with tarfile.open(fileobj=raw, mode='w') as archive:
                for name in names:
                    archive.addfile(tarfile.TarInfo(name))
            with self.assertRaises(ValueError):
                mali_collect.checked(raw.getvalue())
