"""Local contract tests. Never load a vendor library or open graphics devices."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from probes import independent_mali as m


class IndependentMali(unittest.TestCase):
    def test_factory_pins(self):
        pins = json.loads((Path(m.__file__).parents[1]/'evidence'/'target.json')
                          .read_text(encoding='utf8'))['vendor_sha256']
        self.assertEqual(m.MALI_PIN, pins['/usr/lib/aarch64-linux-gnu/' + m.MALI])
        self.assertEqual(m.OSAL_PIN, pins['/usr/lib/libc_secshared.so'])

    def test_helper_review_pin(self):
        helper = Path(m.__file__).with_name('gnome_mali.py')
        self.assertTrue(m.helper_source(helper))
        with patch.object(Path, 'read_text', return_value='modified'):
            with self.assertRaisesRegex(m.Failure, 'helper checksum'):
                m.helper_source(helper)

    def test_target(self):
        root = m.HOME / ('.kirin-gpu-' + 'a' * 16)
        attrs = SimpleNamespace(st_uid=1000, st_mode=0o40700)
        os_mock = SimpleNamespace(getresuid=lambda: (1000, 1000, 1000),
                                  uname=lambda: SimpleNamespace(machine='aarch64', release='5.4.96-arm64-desktop'))
        sys_mock = SimpleNamespace(platform='linux', dont_write_bytecode=True,
                                   flags=SimpleNamespace(isolated=True, no_site=True))
        with patch.object(m, 'os', os_mock), patch.object(m, 'sys', sys_mock), \
                patch.object(Path, 'read_text', return_value='kirin_partition\nVERSION_ID="22.04"\n') as txt, \
                patch.object(Path, 'read_bytes', return_value=b'jammy-independent-1\n'), \
                patch.object(Path, 'resolve', return_value=root), patch.object(Path, 'lstat', return_value=attrs), \
                patch.object(m.subprocess, 'check_output', return_value=b'/dev/sdd8 ext4\n') as find:
            m.guard(root)
            self.assertEqual(find.call_count, 3)
            attrs.st_mode = 0o40755
            with self.assertRaisesRegex(m.Failure, 'private directory'):
                m.guard(root)
            attrs.st_mode = 0o40700
            find.side_effect = [b'/dev/sdd8 ext4', b'/dev/loop0 ext4']
            with self.assertRaisesRegex(m.Failure, 'wrong volume'):
                m.guard(root)
            txt.return_value = 'kirin_station'
            with self.assertRaisesRegex(m.Failure, 'wrong boot'):
                m.guard(root)
            os_mock.getresuid = lambda: (1000, 0, 0)
            with self.assertRaisesRegex(m.Failure, 'account'):
                m.guard(root)

    def test_five_file_bundle(self):
        with tempfile.TemporaryDirectory() as d, patch.object(m, 'regular') as checked:
            folder = Path(d)
            hashes = {}
            for name in m.LIBS:
                (folder/name).write_bytes(name.encode())
                hashes[name] = hashlib.sha256(name.encode()).hexdigest()
            with self.assertRaisesRegex(m.Failure, 'manifest'):
                m.verify_bundle(folder, hashes)
            with patch.object(m, 'MALI_PIN', hashes[m.MALI]), \
                    patch.object(m, 'OSAL_PIN', hashes['libc_secshared.so']):
                m.verify_bundle(folder, hashes)
                self.assertEqual(checked.call_count, 5)
                with self.assertRaisesRegex(m.Failure, 'manifest'):
                    m.verify_bundle(folder, {**hashes, 'extra': '0'*64})
                (folder/'libffi.so.6').unlink()
                with self.assertRaisesRegex(m.Failure, 'library set'):
                    m.verify_bundle(folder, hashes)
                (folder/'libffi.so.6').write_bytes(b'broken')
                with self.assertRaisesRegex(m.Failure, 'library checksum'):
                    m.verify_bundle(folder, hashes)

    def test_file_rejections(self):
        attrs = dict(st_mode=0o100600, st_nlink=1, st_size=10, st_uid=1000)
        for change in (dict(st_mode=0o120600), dict(st_nlink=2), dict(st_size=11),
                       dict(st_mode=0o100664), dict(st_uid=0)):
            with patch.object(Path, 'lstat', return_value=SimpleNamespace(**{**attrs, **change})):
                with self.assertRaisesRegex(m.Failure, 'private file'):
                    m.regular(Path('dummy'), 1000, 10)

    def test_local_read_only_staging(self):
        attrs = dict(st_mode=0o100640, st_nlink=1, st_size=10, st_uid=0, st_gid=1000)
        file = m.LOCAL / '.kirin-gpu-0123456789abcdef' / 'lib' / m.MALI
        with patch.object(Path, 'lstat', return_value=SimpleNamespace(**attrs)):
            m.regular(file, 1000, 10)
        for change in (dict(st_mode=0o100660), dict(st_uid=1000), dict(st_gid=0)):
            with patch.object(Path, 'lstat', return_value=SimpleNamespace(**{**attrs, **change})):
                with self.assertRaisesRegex(m.Failure, 'private file'):
                    m.regular(file, 1000, 10)

    def test_strict_results(self):
        gbm = dict(test='gbm', loaded=True, gbm=True, mali=True, pixels=True, egl=[1, 4])
        m.check_result('gbm', gbm)
        for change in (dict(mali=False), dict(loaded=False), dict(pixels=False),
                       dict(error='driver'), dict(egl=[0, 0]), dict(gbm=1)):
            with self.assertRaises(m.Failure):
                m.check_result('gbm', {**gbm, **change})
        with self.assertRaisesRegex(m.Failure, 'readback'):
            m.check_result('compute', dict(test='compute', loaded=True, mali=True, buffer=False))
        with self.assertRaises(m.Failure):
            m.check_result('inspect', dict(test='inspect', loaded=True))

    def test_worker_timeout_and_isolation(self):
        script = Path('stage/independent_mali.py')
        with patch.object(m.tempfile, 'TemporaryDirectory') as temp, \
                patch.object(m.signal, 'SIGALRM', 14, create=True), \
                patch.object(subprocess, 'run') as run:
            temp.return_value.__enter__.return_value = 'scratch'
            with self.assertRaisesRegex(m.Failure, 'mode'):
                m.launch(script, 'draw', b'{}')
            run.assert_not_called()
            outcome = dict(test='compute', loaded=True, mali=True, buffer=True)
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(outcome).encode())
            self.assertEqual(m.launch(script, 'compute', b'{}'), outcome)
            options = run.call_args.kwargs
            self.assertEqual(options['timeout'], 22)
            self.assertEqual(options['env']['LD_LIBRARY_PATH'], str(script.parent/'lib'))
            self.assertEqual(options['env']['HOME'], 'scratch')
            self.assertFalse({'DISPLAY', 'WAYLAND_DISPLAY', 'LD_PRELOAD', 'SSH_AUTH_SOCK',
                              'DBUS_SESSION_BUS_ADDRESS'} & set(options['env']))
            run.return_value.returncode = 1
            with self.assertRaises(m.Failure):
                m.launch(script, 'compute', b'{}')
            run.return_value.stdout = b'{"error":"initialize 0x3001"}'
            with self.assertRaisesRegex(m.Failure, 'initialize 0x3001'):
                m.launch(script, 'compute', b'{}')
            run.return_value.returncode = -14
            with self.assertRaisesRegex(m.Failure, 'timed out'):
                m.launch(script, 'compute', b'{}')
            run.side_effect = subprocess.TimeoutExpired('probe', 22)
            with self.assertRaises(subprocess.TimeoutExpired):
                m.launch(script, 'compute', b'{}')

    def test_worker_dispatch_with_fake_libraries(self):
        # Exercise the Python dispatch only. No device, loader, resource or alarm calls.
        mock_source = b"""
def compute():
    result.update(mali=True, buffer=True)

def gbm():
    result.update(mali=True, gbm=True, egl=[1,4], pixels=True)
"""
        root = PurePosixPath('stage')
        libs = SimpleNamespace(eglInitialize=True, glClear=True, clGetPlatformIDs=True,
                               gbm_create_device=True)
        mappings = '\n'.join('mapped ' + str(root/'lib') + '/' + name for name in m.LIBS)
        with patch.dict(m.sys.modules, resource=SimpleNamespace(RLIMIT_CORE=1, setrlimit=lambda *a: None)), \
                patch.object(m.signal, 'alarm', create=True), patch.object(m, 'devices'), \
                patch.object(m.os, 'RTLD_LOCAL', 0, create=True), patch.object(m.os, 'RTLD_NOW', 2, create=True), \
                patch.object(m.os, 'environ', {'LD_LIBRARY_PATH': str(root/'lib')}), \
                patch.object(m.ctypes, 'CDLL', return_value=libs), patch.object(Path, 'read_text', return_value=mappings):
            for mode in m.MODES:
                m.check_result(mode, m.worker(root, mode, mock_source))
            with patch.object(Path, 'read_text', return_value=''):
                with self.assertRaisesRegex(m.Failure, 'unexpected library mapping'):
                    m.worker(root, 'gbm', mock_source)
