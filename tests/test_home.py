from pathlib import Path
import io
import tempfile
import unittest
import uuid
from unittest.mock import patch

from scripts import collect, trial_host
from trial import home_build, home_volume, provision_home
from lab.home_check import SPEC


class HomeTests(unittest.TestCase):
    def test_abnormal_headers(self):
        page=bytearray(4096)
        page[1036:1052]=uuid.UUID(SPEC['swap']).bytes
        for signature in (b'S1SUSPEND\0',b'\0'*10):
            page[-10:]=signature
            with self.assertRaises(ValueError):
                home_volume.check_swap(bytes(page),SPEC['swap'])
        page[-10:]=b'SWAPSPACE2'
        home_volume.check_swap(bytes(page),SPEC['swap'])
        with self.assertRaises(ValueError):
            home_volume.check_swap(bytes(page),SPEC['home'])

    def test_ext4_clean_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.img'
            data=bytearray(2048)
            data[1080:1084]=b'\x53\xef\x01\x00'
            data[1128:1144]=uuid.UUID(SPEC['data']).bytes
            path.write_bytes(data)
            home_volume.clean_ext4(path,SPEC['data'])
            for pos,value in ((1082,0),(1082,3),(1120,4),(1256,1),(1080,0)):
                damaged=data.copy()
                damaged[pos]=value
                path.write_bytes(damaged)
                with self.assertRaises(ValueError):
                    home_volume.clean_ext4(path,SPEC['data'])

    def test_no_format_if_layout_changes(self):
        with patch.object(provision_home,'inspect',return_value={}), patch.object(provision_home,'tool') as command:
            with self.assertRaises(ValueError):
                provision_home.create(SPEC)
            command.assert_not_called()

    def test_home_menu_round_trip(self):
        remote={'__name__':'test'}
        exec(compile(trial_host.remote_program('home'),'home','exec'),remote)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def put(name,value):
                remote[name]=root/name
                (root/name).write_bytes(value)
                return {'sha256':collect.digest(value),'size':len(value)}
            old=b'Network\n'*30
            menu=old+b'initrd /kirin-ubuntu-net.gz /kirin-home.gz\n'
            image=home_build.addon(SPEC)
            spec={'offline':{'image':put('IMAGE',b'ram')},'network_image':put('NETWORK',b'net'),
                  'previous_lan':put('LAN',b'lan')['sha256'],'network_menu':put('MENU',old),
                  'image':{'sha256':collect.digest(image),'size':len(image)},
                  'menu':{'sha256':collect.digest(menu),'size':len(menu)}}
            remote.update(checked_stock=lambda s:None,check_menu=lambda f:None,sync_directory=lambda p:None,
                          Path=lambda name:root/Path(name).name)
            with patch.object(remote['os'],'statvfs',create=True) as space:
                space.return_value.f_bavail=1_000_000
                space.return_value.f_frsize=4096
                for wrong in (image[:-10],image+menu+b'X',image+menu[:-2]):
                    with self.assertRaises(ValueError):
                        remote['apply']('install',spec,io.BytesIO(wrong))
                    self.assertEqual(remote['MENU'].read_bytes(),old)
                    self.assertFalse((root/'kirin-home.gz').exists())
                remote['apply']('install',spec,io.BytesIO(image+menu))
                remote['apply']('verify',spec,None)
                self.assertEqual(remote['MENU'].read_bytes(),menu)
                remote['apply']('remove',spec,None)
                self.assertEqual(remote['MENU'].read_bytes(),old)
                self.assertEqual(remote['NETWORK'].read_bytes(),b'net')
                self.assertFalse((root/'kirin-home.gz').exists())
