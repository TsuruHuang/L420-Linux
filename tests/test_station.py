import io
import os
from pathlib import Path
import shlex
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import trial_host, station_host, reserve_host
from trial import workstation_build as build, station_services, home_reserve
from lab import station_check


class Station(unittest.TestCase):
    def test_menu_recovery(self):
        self.menu_case('station')
        self.menu_case('reserve')

    def menu_case(self,profile):
        program=trial_host.remote_program(profile)
        self.assertLess(len(shlex.quote(program)),7600)
        # Reduce only the fixture minimum size to avoid allocating 100 MB per test.
        ns={'__name__':'fixture'}
        exec(program.replace('100000000<image','1024<image'),ns)
        with tempfile.TemporaryDirectory(dir=trial_host.BASE) as name:
            folder=Path(name)
            old=b'menuentry one\nmenuentry two\n'+b'x'*2000+b'\n'
            updated=old+b'menuentry three\ninitrd /kirin-station.gz\n'
            img=b'fixture'*4096
            if profile=='reserve':
                old=updated.replace(b'initrd',b'rdinit=/station-init\ninitrd')
                updated=old.replace(b'/station-init',b'/reserve-init').replace(
                    b'/kirin-station.gz',b'/kirin-station.gz /kirin-reserve.gz')
                img=img[:3800]
            record=station_host.describe
            data=dict(before=record(old),menu=record(updated),image=record(img),
                      keep={'kirin-gnome.gz':record(b'known')['sha256']})
            (folder/'kirin-gnome.gz').write_bytes(b'known')
            ns.update(MENU=folder/'custom.cfg',checked_stock=lambda s:None,check_menu=lambda p:None,
                      sync_directory=lambda p:None,Path=lambda p:folder if p=='/boot' else folder/Path(p).name)
            ns['MENU'].write_bytes(old)
            run=ns['apply']
            with patch.object(ns['os'],'statvfs',create=True) as fs:
                fs.return_value=SimpleNamespace(f_bavail=409600,f_frsize=4096)
                for wire in (img[:-3],img+old,img+updated+b'bad'):
                    with self.assertRaises(ValueError):
                        run('install',data,io.BytesIO(wire))
                    self.assertEqual(ns['MENU'].read_bytes(),old)
                    self.assertFalse((folder/('kirin-'+profile+'.gz')).exists())
                run('install',data,io.BytesIO(img+updated))
                run('verify',data,None)
                with self.assertRaises(ValueError):
                    run('install',data,io.BytesIO(img+updated))
                self.assertEqual(ns['MENU'].read_bytes(),updated)
                run('remove',data,None)
                self.assertEqual(ns['MENU'].read_bytes(),old)
                self.assertFalse((folder/('kirin-'+profile+'.gz')).exists())

    def test_reserve_guard(self):
        from tests.fixtures import system_manifest
        with patch.object(reserve_host.system_host, 'MANIFEST', system_manifest()):
            self.assertLess(len(reserve_host.maintenance()),7800)
        class File:
            name='home.img'
            def lstat(self):
                return SimpleNamespace(st_mode=0o100600,st_dev=1,st_uid=0,st_gid=0,st_nlink=1,
                                       st_size=16*1024**3,st_blocks=(16*1024**3-gap)//512)
            def resolve(self):
                return self
            def stat(self):
                return self.lstat()
        f=File()
        f.parent=f
        with patch.object(os,'open',side_effect=AssertionError('unexpected write')), \
             patch.object(os,'statvfs',return_value=SimpleNamespace(f_bavail=0,f_frsize=4096),create=True):
            for gap in (0,589824,128*1024**2):
                with self.assertRaises(ValueError):
                    home_reserve.reserve_home(f,16*1024**3,lambda:None,1024**3,589824)
            gap=0
            self.assertFalse(home_reserve.reserve_home(f,16*1024**3,lambda:None,1024**3))

    def test_fixed_catalog(self):
        from trial import offline_apps
        self.assertEqual(set(offline_apps.ITEMS),set(station_services.CATALOG))
        with patch.object(offline_apps.sp,'run',return_value=SimpleNamespace(
                returncode=1,stdout='eog installed\nzip not-installed\ntree installed\n')):
            self.assertEqual(offline_apps.installed(),{'tree','eog'})
        self.assertEqual(set(build.stage.EXTRA),
                         set(station_services.CATALOG).union(*station_services.CATALOG.values()))
        self.assertNotIn('network-manager',station_services.CATALOG)
        self.assertNotIn('wpasupplicant',station_services.CATALOG)
        self.assertEqual(station_check.spec()['system_size'],3072*1024**2)
        self.assertIn('noresume',build.FLAGS.split())
        self.assertIn('rdinit=/station-init',build.FLAGS.split())

    def test_login_encryption(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        with patch.dict(sys.modules,{'termios':SimpleNamespace()}):
            from trial import station_vault as vault
        self.assertIs(vault.AESGCM,AESGCM)
        saved=[]
        fake=SimpleNamespace(read_bytes=lambda:saved[-1],
                             lstat=lambda:SimpleNamespace(st_mode=0o100600,st_uid=0,st_size=len(saved[-1])))
        with patch.object(vault,'store',side_effect=lambda _,raw,initial:saved.append(raw)), \
             patch.object(os,'geteuid',return_value=0,create=True):
            password=os.urandom(14).hex().encode()
            sample=b'616263 '+os.urandom(32).hex().encode()
            save,data=vault.open_session(fake,password,True)
            self.assertEqual(data,b'')
            with self.assertRaises(ValueError):
                save(b'invalid network')
            save(sample)
            self.assertNotIn(sample,saved[-1])
            self.assertNotIn(password,saved[-1])
            self.assertEqual(vault.open_session(fake,password)[1],sample)
            with self.assertRaises(vault.InvalidTag):
                vault.open_session(fake,os.urandom(15))
            original=saved[-1]
            saved[-1]=original[:-1]+bytes([original[-1]^1])
            with self.assertRaises(vault.InvalidTag):
                vault.open_session(fake,password)
            save(b'')
            self.assertEqual(vault.open_session(fake,password)[1],b'')
