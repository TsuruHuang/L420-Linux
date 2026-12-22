from pathlib import Path
import io
import os
import tempfile
import unittest
from unittest.mock import patch
from scripts import collect,system_host,trial_host
from lab.system_check import spec


class SystemTests(unittest.TestCase):
    def test_only_brand_new_system_file(self):
        ns={'__name__':'unit'}
        exec(compile(system_host.program(),'system','exec'),ns)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            ns.update(FOLDER=folder,DATA=folder,verify=lambda cfg:None)
            cfg=dict(spec(),system_size=32*1024**3)
            ns['require'](cfg['system']!=cfg['home'],'different identities')
            with patch.object(ns['os'],'open') as opening:
                with self.assertRaises(ValueError):
                    ns['system_volume']('create',dict(cfg,system=cfg['home']))
                opening.assert_not_called()
            self.assertIn('os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW',system_host.program())
            self.assertNotIn('def create(',system_host.program())

    def test_system_menu_roundtrip_and_fallback_protection(self):
        ns={'__name__':'unit'}
        exec(compile(trial_host.remote_program('system'),'menu','exec'),ns)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            def put(name,content):
                ns[name]=folder/name
                ns[name].write_bytes(content)
                return record(content)
            def record(content):
                return dict(size=len(content),sha256=collect.digest(content))
            prior=b'Workspace\n'*20+b'initrd /kirin-ubuntu-net.gz /kirin-home.gz\n'
            menu=prior+b'initrd /kirin-ubuntu-net.gz /kirin-system.gz\n'
            image=b'system'*700
            info=dict(offline={'image':put('IMAGE',b'ram')},network_image=put('NETWORK',b'net'),
                      previous_lan=put('LAN',b'lan')['sha256'],network_menu=put('MENU',prior),
                      home_image=put('kirin-home.gz',b'workspace'),image=record(image),menu=record(menu))
            ns.update(checked_stock=lambda _:None,check_menu=lambda _:None,sync_directory=lambda _:None,
                      Path=lambda name:folder/Path(name).name)
            with patch.object(os,'statvfs',create=True) as space:
                space.return_value.f_bavail=1000000
                space.return_value.f_frsize=4096
                for bad in (image[:-10],image+menu+b'X',image+menu[:-4]):
                    with self.assertRaises(ValueError):
                        ns['apply']('install',info,io.BytesIO(bad))
                    self.assertEqual(ns['MENU'].read_bytes(),prior)
                    self.assertFalse((folder/'kirin-system.gz').exists())
                ns['apply']('install',info,io.BytesIO(image+menu))
                ns['apply']('verify',info,None)
                ns['kirin-home.gz'].write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    ns['apply']('remove',info,None)
                ns['kirin-home.gz'].write_bytes(b'workspace')
                ns['apply']('remove',info,None)
                self.assertEqual(ns['MENU'].read_bytes(),prior)
                self.assertEqual(ns['kirin-home.gz'].read_bytes(),b'workspace')
                self.assertFalse((folder/'kirin-system.gz').exists())

    def test_block_unsafe_versions(self):
        for profile in ('system','system2'):
            with self.assertRaisesRegex(ValueError,'unsafe'):
                trial_host.restart_once(None,None,profile)
            with self.assertRaisesRegex(ValueError,'unsafe'):
                trial_host.operate(None,None,'install',None,profile)
        with self.assertRaisesRegex(ValueError,'unsafe'):
            trial_host.operate(None,None,'remove',None,'guard')
        with self.assertRaisesRegex(ValueError,'writable mode blocked'):
            trial_host.operate(None,None,'install',None,'managed')
        with self.assertRaisesRegex(ValueError,'unsafe'):
            trial_host.restart_once(None,None,'managed')
        with self.assertRaisesRegex(ValueError,'unsafe'):
            trial_host.restart_once(None,None,'warm')
        with self.assertRaisesRegex(ValueError,'writable mode blocked'):
            trial_host.operate(None,None,'install',None,'warm')
        with self.assertRaisesRegex(ValueError,'unsafe'):
            trial_host.operate(None,None,'remove',None,'link')

    def test_session_marker_filters_inputs(self):
        from trial.home_volume import require
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'etc/kirin').mkdir(parents=True)
            marker=root/'etc/kirin/linked-v1'
            ns=dict(S={'HOLDER':None,'HOME':None},os=os,root=root,require=require,
                    Path=lambda path:root/Path(path).name)
            import stat
            ns['stat']=stat
            script=Path(__file__).resolve().parents[1]/'trial/linked.py'
            exec(compile(script.read_text(),str(script),'exec'),ns)
            with patch.object(Path,'is_mount',return_value=True):
                # Windows has no POSIX directory ownership/mode checks.
                old_stat=Path.stat
                def owner(path,*a,**kw):
                    st=old_stat(path,*a,**kw)
                    return os.stat_result([st.st_mode & ~0o022,st.st_ino,st.st_dev,st.st_nlink,0,0,
                                           st.st_size,st.st_atime,st.st_mtime,st.st_ctime])
                with patch.object(Path,'stat',owner):
                    ns['record_session']()
                    self.assertEqual(marker.read_text().strip(),'offline')
                    (root/'link-connected').touch()
                    (root/'link-login').write_text('arbitrary message')
                    ns['record_session']()
                    self.assertEqual(marker.read_text().strip(),'lan')
                    (root/'link-login').write_text('ok')
                    ns['record_session']()
                    self.assertEqual(marker.read_text().strip(),'online')
                    marker.write_text('unrecognized')
                    with self.assertRaises(ValueError):
                        ns['record_session']()
                    self.assertEqual(marker.read_text(),'unrecognized')

    def test_sparse_copy_no_reuse_and_exact_content(self):
        from trial.ram_copy import copy_extents
        raw=bytes(1024**2)+b'hello'+bytes(200000)+b'end'
        with tempfile.TemporaryFile() as source,tempfile.TemporaryFile() as dest:
            source.write(raw)
            source.flush()
            def read(fd,size,off):
                os.lseek(fd,off,0)
                return os.read(fd,size)
            def write(fd,data,off):
                os.lseek(fd,off,0)
                return os.write(fd,data)
            with patch.object(os,'pread',read,create=True),patch.object(os,'pwrite',write,create=True):
                copy_extents(source.fileno(),dest.fileno(),len(raw))
                dest.seek(0)
                self.assertEqual(dest.read(),raw)
                with self.assertRaises(ValueError):
                    copy_extents(source.fileno(),dest.fileno(),len(raw))
