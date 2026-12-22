import io
from pathlib import Path
import tarfile
import unittest
from unittest.mock import patch

from scripts import l420_host, trial_host, l420_media
from scripts.boot_archive import members
from trial import l420_build as native, reserve_build


class NativeDesktopTests(unittest.TestCase):
    def test_only_append(self):
        old = (b"menuentry a {}\nmenuentry b {}\n"
               b"menuentry 'Ubuntu 24.04 GNOME Desktop' --id 'kirin-station' {\n"
               b"linux /kernel "+reserve_build.FLAGS.encode()+
               b"\ninitrd /kirin-ubuntu-net.gz /kirin-station.gz /kirin-reserve.gz\n}\n")
        result = l420_host.menu(old)
        self.assertTrue(result.startswith(old))
        tail = result[len(old):]
        self.assertIn(b'Ubuntu 24.04 Desktop',tail)
        self.assertIn(b' noresume ',tail)
        self.assertIn(b' rdinit=/noble-init',tail)
        self.assertNotIn(b'resume=',tail)
        self.assertNotIn(b'kirin.target',tail)
        self.assertNotIn(b'kirin-station',tail)
        for broken in (result,old.replace(b'noresume',b'resume=/dev/x'),old[:-1],
                       old.replace(b'/kirin-reserve.gz',b''),old+b'x'*8192+b'\n'):
            with self.assertRaises(ValueError):
                l420_host.menu(broken)

    def test_reversible_menu(self):
        program = trial_host.remote_program('noble')
        self.assertIn('data.startswith(MENU.read_bytes())',program)
        self.assertIn("data.count(b'menuentry ')==4",program)
        self.assertIn("old=MENU.read_bytes()[:before['size']]",program)
        self.assertIn('checked_stock(spec)',program)
        self.assertNotIn('kirin-station.gz',program)
        self.assertNotIn('reboot',program)
        self.assertIn("dest.open('xb')",l420_media.RECEIVE)

    def test_refuse_wrong_geometry(self):
        with self.assertRaises(ValueError):
            native.addon(dict(disk='vda'),b'')
        with self.assertRaises(ValueError):
            native.addon(dict(disk='sdd',parts=[]),b'')

    def test_receipt_guards(self):
        ok = b'KIRIN-DATA 0 0 1\nKIRIN-STATUS home 1 0 0 1 0\nKIRIN-STATUS system 1 0 0 1 0\n'
        with patch('scripts.volume_inspect.inspect',side_effect=lambda run:run('test')):
            l420_host.volumes(lambda _:ok)
            for bad in (b'',ok.replace(b'0 0 1\n',b'0 0 0\n'),ok.replace(b'1 0 0 1 0',b'1 0 0 0 0'),
                        ok.replace(b'1 0 0 1 0',b'1 0 0 1 4')):
                with self.assertRaises(ValueError):
                    l420_host.volumes(lambda _:bad)

    def test_support_payload(self):
        files = {}
        native.support(files)
        self.assertIn(b'/opt/kirin-wifi',files['radio.py'][1])
        self.assertNotIn(b'def serve',files['radio.py'][1])
        self.assertIn(b'nogateway',files['radio.py'][1])
        self.assertIn(b'Secret.password_store_sync',files['payload/usr/local/bin/wifi'][1])
        self.assertIn(b'PasswordAuthentication no',files['payload/etc/kirin/debug.conf'][1])
        raw = members(native.pack(b'entry',files))[1]
        self.assertEqual(set(raw),{'system.tar','noble-init'})
        with tarfile.open(fileobj=io.BytesIO(raw['system.tar'][1])) as tar:
            for file in tar:
                self.assertFalse(Path(file.name).is_absolute())
                data = tar.extractfile(file).read()
                for marker in (b'labuser',b'virtio-gpu',b'noble-check',b'mke2fs',b'mkfs.',
                               b'linux,dummy-virt',b'BEGIN OPENSSH PRIVATE KEY'):
                    self.assertNotIn(marker,data)
        self.assertIn(b'WaylandEnable=false',files['setup.py'][1])
        self.assertIn(b'dpkg-statoverride',files['setup.py'][1])

    def test_shutdown_and_first_boot(self):
        code = (native.HERE/'l420_boot.py').read_text()
        self.assertLess(code.index('protect()\n    radio'),code.index('volume.start('))
        self.assertLess(code.index('radio = start_radio()'),code.index('volume.start('))
        self.assertLess(code.index('verified_source(name)'),code.index('partial.mkdir'))
        self.assertLess(code.index('partial.rename(target)'),code.index("os.execve('/sbin/init'"))
        self.assertNotIn('umount -l',code)
        self.assertLess(code.index('detach(dev)\n    elif'),code.index("S['reserve_home']"))
        self.assertLess(code.index("S['clean_ext4'](data"),code.index("libc.reboot("))
        for bad in ('mke2fs','mkfs','/dev/sdd','/dev/vda','labuser','mount -a'):
            self.assertNotIn(bad,code)


class NativeRecoveryTests(unittest.TestCase):
    def test_recheck_pair_before_activation(self):
        from scripts import l420_recover as recover
        from unittest.mock import Mock
        import sys
        from tests.fixtures import system_manifest
        run=Mock()
        with patch.object(recover.host, 'MANIFEST', system_manifest()), \
             patch.object(sys,'argv',['test','user@host','switch']), \
             patch.object(sys.stdin,'isatty',return_value=True), \
             patch.object(recover.getpass,'getpass',return_value=''), \
             patch.object(recover.inspect_boot,'command_runner',return_value=run), \
             patch.object(recover.volume_inspect,'recover') as activate:
            run.return_value=b'incomplete'
            with self.assertRaises(ValueError):
                recover.main()
            run.assert_called_once()
            activate.assert_not_called()

    def test_watch_is_diskless(self):
        from trial import l420_watch_build as watch
        source=members(watch.addon())[1]
        self.assertEqual(set(source),{'watch-init','watch.py','watch.service'})
        self.assertIn(b'ExecStart=/usr/bin/touch /run/child-ok',source['watch.service'][1])
        self.assertIn(b'if disposable()',source['watch.py'][1])
        for name in ('system.img','home.img','/dev/sdd','network.tar','kirin-home','wpa_supplicant'):
            self.assertNotIn(name.encode(),b''.join(raw for _,raw in source.values()))
        self.assertNotIn('kirin_system',watch.FLAGS)
        self.assertIn(' noresume ',watch.FLAGS)
        program=trial_host.remote_program('noble-watch')
        self.assertIn("data[:spec['pos']]==MENU.read_bytes()[:spec['pos']]",program)
        self.assertIn("data.count(b'menuentry ')==4",program)
        self.assertNotIn('reboot',program)
