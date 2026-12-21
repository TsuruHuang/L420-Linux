import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock,patch

import zstandard
from scripts import factory_client as client, factory_media as media, factory_portable as portable
from scripts import factory_install as host, partition_backup as backup


class PortableKit(unittest.TestCase):
    def scratch(self):
        d=tempfile.TemporaryDirectory(dir=host.collect.ROOT)
        self.addCleanup(d.cleanup)
        return Path(d.name)

    def test_inventory_is_limited(self):
        items=media.inventory()
        self.assertEqual(len(items),7)
        self.assertEqual(items['jammy.squashfs'],host.prep.kit.MEDIA)
        self.assertNotIn(host.prep.PACK_NAME,items)
        for name in items:
            self.assertEqual(Path(name).name,name)
            self.assertFalse(name.startswith(('wpasupplicant','iw_','rfkill')))
        self.assertEqual(sum(n.endswith('.deb') for n in items),5)

    def test_no_history_or_vendor_material_in_templates(self):
        root=self.scratch()
        portable.templates(root)
        for path in root.rglob('*'):
            if path.is_file():
                self.assertLess(path.stat().st_size,100000)
                self.assertNotIn(path.suffix,('.dpapi','.deb','.gz','.key','.zip','.log'))
                self.assertIn(path.relative_to(root).parts[0],('trial','probes','scripts','evidence'))
        self.assertEqual(set(json.loads((root/'evidence/boot.json').read_bytes())),{'verified_files'})
        self.assertTrue((root/'trial/independent/factory_profile.py').is_file())

    def test_clean_cache_never_replaces_bad_files(self):
        source=self.scratch()
        dest=self.scratch()
        payload=b'sample'
        (source/'file').write_bytes(payload)
        with patch.object(media,'inventory',return_value={'file':(6,hashlib.sha256(payload).hexdigest())}), \
                patch.object(media,'read'):
            media.populate(dest,str(source))
            self.assertEqual((dest/'file').read_bytes(),payload)
            (dest/'file').write_bytes(b'broken')
            with self.assertRaises(ValueError):
                media.populate(dest,str(source))
            self.assertEqual((dest/'file').read_bytes(),b'broken')

    def test_malformed_download_not_published(self):
        dest=self.scratch()
        reply=io.BytesIO(b'tamper')
        reply.geturl=lambda:'https://example.invalid/file'
        with patch.object(media,'inventory',return_value={'file':(6,'a'*64)}), \
                patch.object(media.urllib.request,'urlopen',return_value=reply):
            with self.assertRaises(ValueError):
                media.populate(dest,'https://example.invalid')
            self.assertEqual(list(dest.iterdir()),[])

    def test_invalid_network_archives(self):
        for data in (b'',b'!<arch>\n',b'!<arch>\n'+bytes(60)):
            with self.assertRaises(ValueError):
                list(media.package_rows(data))

    def test_local_check_never_connects(self):
        folder=self.scratch()
        with patch.object(client,'local_check') as verify,patch.object(client,'connect') as conn:
            client.perform('local','','',folder,folder/'data',None,'',Mock(),Mock())
            verify.assert_called_once()
            conn.assert_not_called()
            self.assertFalse((folder/'data').exists())

    def test_existing_install_rejected_before_enrollment(self):
        path=self.scratch()
        run=Mock(return_value=b'{"status":"stop","checks":{"seven_partitions_and_mounts":"different"}}')
        send=Mock()
        user=Mock()
        with self.assertRaisesRegex(ValueError,'seven-partition'):
            host.enroll(run,send,'stage',None,(None,None,None),None,path,path,user)
        send.assert_not_called()
        user.assert_not_called()
        self.assertEqual(list(path.iterdir()),[])

    def test_completed_or_partial_install_cannot_resume(self):
        path=self.scratch()
        name='machine-abc12345'
        (path/name).mkdir()
        self.assertEqual(client.valid_folder(path,name),path/name)
        (path/name/'started.dpapi').touch()
        for bad in (name,'../'+name,'machine-abcdefgh'):
            with self.assertRaises(ValueError):
                client.valid_folder(path,bad)

    def test_encrypted_backup_and_short_stream(self):
        size=1024*1024
        def frame(number):
            data=bytearray(size)
            if number!=1:
                data[1080:1082]=b'\x53\xef'
            content=zstandard.ZstdCompressor(write_checksum=True).compress(data)
            return struct.pack('>I',len(content))+content+bytes(4)+hashlib.sha256(content).digest()
        stream=b''.join(frame(n) for n in backup.ORDER)
        with patch.object(backup,'PARTS',[[0,size//512]]*7), \
                patch.object(backup.shutil,'disk_usage',return_value=Mock(free=10<<30)):
            for payload,status in ((stream[:-1],0),(stream,1),(stream+b'x',0)):
                folder=self.scratch()
                with self.assertRaises(ValueError):
                    backup.store_stream(io.BytesIO(payload),folder,'test',lambda:status)
                self.assertFalse((folder/'verified.dpapi').exists())
            folder=self.scratch()
            notify=Mock()
            backup.store_stream(io.BytesIO(stream),folder,'test',lambda:0,notify)
            self.assertEqual(backup.unseal(folder/'verified.dpapi'),backup.unseal(folder/'volumes.dpapi'))
            self.assertGreaterEqual(notify.call_count,6)

    def test_compatibility_warning_can_cancel_before_staging(self):
        from scripts import factory_wizard
        wizard=Mock()
        with patch.object(factory_wizard.messagebox,'askyesno',return_value=False) as popup:
            self.assertFalse(factory_wizard.Wizard.prompt(wizard,'COMPAT','Data 256 GB'))
            self.assertIn('Data 256 GB',popup.call_args.args[1])
            self.assertEqual(popup.call_args.kwargs['default'],'no')
        self.assertIn('主板',factory_wizard.message(ValueError('seven-partition preflight: board')))

    def test_preview_does_not_start_backup(self):
        conn=Mock()
        conn.maintenance.return_value=b'KIRIN-PREVIEW 00000000-0000-4000-8000-000000000000'
        info={'table':'fixture'}
        record=dict(info=info,worker=host.collect.digest(host.prep.worker(info)))
        approve=Mock()
        host.run_session(self.scratch(),None,None,record,False,connection=conn,approve=approve)
        conn.backup.assert_not_called()
        approve.assert_not_called()
