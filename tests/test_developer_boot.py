import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch, Mock
from trial import test22_build as dev
from scripts.test22 import extend
from lab.oem_compat import parts
from probes.developer_check import verify_files


class DeveloperBoot(unittest.TestCase):
    def test_jammy_ssh_checks_both_device_and_subtree(self):
        ssh=dev.ssh_helper()
        self.assertNotIn(b'stat -c %r',ssh)
        self.assertIn(b'findmnt -nrvo SOURCE -M /)" = /dev/sdd5',ssh)
        self.assertIn(b'/root/.kirin-test22/rootfs ext4',ssh)
        self.assertIn(b'cat /sys/class/block/sdd8/ro',ssh)
        self.assertIn(b"'/dev/sdd8 ext4'",dev.pkg.read('partition_ssh.sh'))

    def test_post_login_digests_and_permissions(self):
        base=Path('/test')
        p=Mock()
        p.parts=('test','item')
        p.resolve.return_value=p
        p.lstat.return_value=SimpleNamespace(st_mode=0o100644,st_uid=0,st_gid=0,st_size=3)
        p.read_bytes.return_value=b'abc'
        assets={'item':[0o644,hashlib.sha256(b'abc').hexdigest()]}
        with patch.object(type(base),'__truediv__',return_value=p):
            self.assertEqual(verify_files(assets,base)['matched'],1)
            p.lstat.return_value.st_mode=0o100666
            self.assertEqual(verify_files(assets,base)['changed'],['item'])
            p.lstat.return_value.st_mode=0o100644
            p.read_bytes.return_value=b'xyz'
            self.assertEqual(verify_files(assets,base)['changed'],['item'])
            p.read_bytes.side_effect=PermissionError
            self.assertEqual(verify_files(assets,base)['unavailable'],['item'])
            p.lstat.side_effect=FileNotFoundError
            self.assertEqual(verify_files(assets,base)['changed'],['item'])
        with self.assertRaises(ValueError):
            verify_files({'../outside':[0o644,'']},base)

    def setUp(self):
        self.old=(b"menuentry 'Ubuntu 22.04 Independent' 'kirin-partition' {\nlinux "+
                  dev.boot.split.FLAGS.encode()+b"\ninitrd /kirin-ubuntu-net.gz /kirin-partition-r1.gz\n}\n"+
                  b"menuentry 'Ubuntu 24.04 GNOME Desktop' { noresume }\n"+
                  b"menuentry 'Ubuntu 22.04 Maintenance RAM' { noresume }\n")
        self.cfg=dict(disk='sdd',swap=str(uuid.uuid4()),data=str(uuid.uuid4()),
                      parts=parts(),anchor=2,bytes=dev.kit.MEDIA[0],sha256=dev.kit.MEDIA[1],
                      volume=str(uuid.uuid4()))

    def test_only_one_extra_entry(self):
        extra=extend(self.old)
        self.assertEqual(extra.count(b'menuentry '),1)
        self.assertIn(b'Ubuntu 22.04 Test',extra)
        self.assertIn(b'kirin_partition kirin_test22',extra)
        self.assertNotIn(b'kirin-partition-r1.gz',extra)
        for modified in (self.old+extra,self.old.replace(b'noresume',b'resume=bad'),
                         self.old.replace(b'partition-r1.gz',b'changed.gz'),b'set default=1\n'+self.old):
            with self.assertRaises(ValueError):
                extend(modified)

    def test_overlay_never_imports_partition_writer(self):
        with patch.object(dev,'bundle',return_value={}):
            entry,files=dev.parts(self.cfg)
        src=files[dev.boot.ENTRY][1]
        self.assertIn(b'grep -qw kirin_test22',entry)
        self.assertIn(b'for n in (1,2,3,4,6,7,8)',src)
        self.assertIn(b"disk+'5'",files['layout.py'][1])
        self.assertEqual(json.loads(files['etc/kirin/preview.json'][1]),self.cfg)
        for bad in (b'resize2fs',b'mke2fs',b'write_access',b'--lazy',b'/dev/vda',b'second_pass',
                    b'dummy-virt',b'.account-test',b'kirin_daily',b'test22.service'):
            self.assertNotIn(bad,src+entry)
        self.assertIn(b'private.mkdir(mode=0o700)',src)
        self.assertIn(b'if not os.path.lexists(private)',src)
        self.assertIn(b"with permit.open('xb')",src)
        self.assertLess(src.index(b"configure('verify')"),src.index(b"with permit.open('xb')"))
        self.assertLess(src.index(b'first_login()\n    enter()'),src.index(b'if __name__'))

    def test_reject_other_media_and_layout(self):
        for key,value in [('parts',parts()[:7]),('sha256',''),('bytes',0)]:
            with self.assertRaises(ValueError):
                dev.parts(dict(self.cfg,**{key:value}))

    def test_read_only_verification_can_execute_python(self):
        env={}
        raw=dev.pkg.read('test22_root.py')
        routine=dev.kit.section(raw,b'def mount_data(',b'def boot():')
        exec(routine,env)
        env.update(root=Path('missing-root'),holder=Path('missing-source'),cfg=self.cfg,
                   check=dev.check,guard={'check_layout':lambda cfg:'fixture'},
                   mounted_at=lambda path,*args:args[-2].split(','))
        self.assertIn('noexec',env['mount_data']('fixture',False))
        verify=env['mount_data']('fixture',False,verify=True)
        self.assertIn('ro',verify)
        self.assertNotIn('noexec',verify)
        with self.assertRaises(ValueError):
            env['mount_data']('fixture',True,verify=True)

    def test_staging_is_separate(self):
        code=dev.pkg.read('test22_uos.py')
        compile(code,'uos','exec')
        self.assertIn(b'os.replace(str(tmp),str(menu))',code)
        self.assertIn(b'os.link(str(tmp),str(layer))',code)
        for bad in (b'poweroff',b'reboot',b'--force',b'mke2fs',b'test.unlink',b'rmtree',b'shell=True'):
            self.assertNotIn(bad,code)

    def test_stage_and_detach_on_disposable_files(self):
        # Only exercise publication on temporary files. Bypass the UOS-only inventory.
        env={}
        code=dev.pkg.read('test22_uos.py').split(b'\ntry:\n    main()')[0]
        exec(compile(code,'test22-uos','exec'),env)
        extra=extend(self.old)
        blob=b'fixture'
        sha=lambda b:hashlib.sha256(b).hexdigest()
        spec=dict(original=self.old,extra=extra,before=sha(self.old),after=sha(self.old+extra),
                  length=len(blob),layer=sha(blob))
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            menu=Path(folder)/'custom.cfg'
            layer=Path(folder)/'test.gz'
            menu.write_bytes(self.old)
            env.update(menu=menu,layer=layer,spec=spec,action='stage',validate=lambda _:None,
                       digest=lambda p:sha(p.read_bytes()),sp=SimpleNamespace(DEVNULL=-3,run=lambda *a,**k:None),
                       os=SimpleNamespace(fdopen=env['os'].fdopen,fsync=env['os'].fsync,
                                          link=env['os'].link,replace=env['os'].replace,sync=lambda:None))
            for bad in (blob[:-1],blob+b'!',b'X'+blob[1:]):
                env['sys']=SimpleNamespace(stdin=SimpleNamespace(buffer=io.BytesIO(bad)))
                with self.assertRaises(ValueError):
                    env['main']()
                self.assertFalse(layer.exists())
                self.assertEqual(menu.read_bytes(),self.old)
            env['sys']=SimpleNamespace(stdin=SimpleNamespace(buffer=io.BytesIO(blob)))
            env['main']()
            self.assertEqual(menu.read_bytes(),self.old+extra)
            self.assertEqual(layer.read_bytes(),blob)
            env['action']='detach'
            env['main']()
            self.assertFalse(layer.exists())
            self.assertEqual(menu.read_bytes(),self.old)
