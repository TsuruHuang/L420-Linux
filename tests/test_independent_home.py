from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts import independent_home as host
from trial.independent import uos_home as view


class HomeTests(unittest.TestCase):
    def test_scope(self):
        for apply in (False, True):
            src = host.payload({}, {}, apply)
            self.assertLess(src.index(b'if not apply:'),src.index(b'create_file(RECORD'))
            self.assertIn(b"expose(s, dev, cfg, record, preview=True)",src)
            self.assertIn(b"After=kirin-shared.service",src)
            self.assertIn(b"BindsTo=kirin-shared.service",src)
            self.assertIn(b"PartOf=kirin-shared.service",src)
            self.assertIn(b"WantedBy=kirin-shared.service",src)
            for op in (b'--force',b'--lazy',b'mkfs',b'--setrw',b'--recursive',b'os.chown',
                       b'unlink(',b'os.replace',b'fstab',b'/dev/vda',b'reboot'):
                self.assertNotIn(op,src)

    def test_busy_does_not_change_startup(self):
        with patch.object(view.os, 'getuid', return_value=0, create=True), patch.object(Path, 'is_mount', return_value=True), \
             patch.object(view, 'operate', side_effect=subprocess.CalledProcessError(32, ['umount'])), \
             patch.object(view.subprocess, 'run') as run:
            with self.assertRaises(subprocess.CalledProcessError):
                view.control('off')
            run.assert_not_called()

    def test_mount_limits(self):
        rows=[['1','0','8:1','/Shared', str(Path('/mnt/Shared')),'rw,nodev,nosuid,noexec,noatime'],
              ['2','0','8:1','/home/demo',str(view.TARGET),'rw,nodev,nosuid,noexec,noatime']]
        dev=Mock()
        dev.stat.return_value.st_rdev=14
        def folder(path,uid,mode):
            return SimpleNamespace(st_dev=14,st_ino=35 if path==view.TARGET else 34)
        s=SimpleNamespace(data_rows=lambda x:rows, flag=lambda x:0, PUBLIC=Path('/mnt/Shared'),
                          protected_dir=folder,FLAGS={'nodev','nosuid','noexec','noatime'})
        def verify():
            view.check_views(s,dev,dict(inode=34),dict(home=35))
        verify()
        for i,bad in ((3,'/'),(3,'/home'),(3,'/home/user/docs'),(4,'/mnt/Shared'),(5,'rw')):
            before,rows[1][i]=rows[1][i],bad
            with self.assertRaises(RuntimeError):
                verify()
            rows[1][i]=before
        rows.append(rows[0])
        with self.assertRaises(RuntimeError):
            verify()
