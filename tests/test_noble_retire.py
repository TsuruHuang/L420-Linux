from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import noble_retire as host


class Retirement(unittest.TestCase):
    def setUp(self):
        self.ns={'__name__':'test'}
        self.code=host.program()
        exec(self.code,self.ns)

    def test_mount_identity(self):
        template='57 0 8:5 /Shared /mnt/Shared rw,nodev\n63 0 8:5 /home/user /mnt/UOS-Home rw,nodev'
        def read(p):
            if p.name=='dev':
                return '8:5'
            return template
        with patch.object(Path,'read_text',read):
            self.assertEqual(len(self.ns['views']()),2)
            template+='\n64 0 8:5 / /other rw'
            with self.assertRaisesRegex(ValueError,'Data mounts'):
                self.ns['views']()

    def test_only_known_counters_on_original_system(self):
        result=(b'Pass 5: Checking group summary information\nFree blocks count wrong (7763868, counted=6678184).\n'
                b'Fix? no\n\nFree inodes count wrong (2043405, counted=1927376).\nFix? no\n\n'
                b'image: 53747/2097152 files (0.8% non-contiguous), 624740/8388608 blocks\n')
        self.ns['cmd']=lambda *a,**kw:result
        self.ns['fscheck']('image','system',True)
        for kind,old in [('system',False),('home',True),('home',False)]:
            with self.assertRaisesRegex(ValueError,'unexpected read-only'):
                self.ns['fscheck']('image',kind,old)
        result+=b'additional errors\n'
        with self.assertRaisesRegex(ValueError,'unexpected read-only'):
            self.ns['fscheck']('image','system',True)

    def test_non_ram_never_resized(self):
        with patch.dict(self.ns,{'cmd':lambda *a,**kw:self.fail('unexpected call')}):
            with self.assertRaisesRegex(ValueError,'RAM only'):
                self.ns['shrink'](Path('sample'),'home',[],False)
        self.assertEqual(self.ns['TARGET'],{'system':'.noble-desktop-v1','home':'.kirin-noble-source'})
        for line in self.code.splitlines():
            if "cmd('resize2fs'" in line:
                self.assertIn("'trial'",line)
            if "cmd('e2fsck','-fp'" in line:
                self.assertIn("'trial'",line)
        for name in ('mkfs','rmtree','--lazy','reboot','--force'):
            self.assertNotIn(name,self.code)

    def test_no_repeat_after_start(self):
        with patch.object(host.backup,'enrollment',return_value=({},'paired')), \
                patch.object(host.archive,'unseal',return_value=b'[]'), \
                patch.object(host.backup,'check_pair',return_value='paired'), \
                patch.object(host,'START',SimpleNamespace(exists=lambda:True)):
            for mode in ('rehearse','retire'):
                with self.assertRaisesRegex(ValueError,'already started'):
                    host.payload(mode)
            with self.assertRaises(ValueError):
                host.payload('unknown')

    def test_only_scratch_directory_time_can_differ(self):
        allow=self.ns['directory_times_only']
        directory=(0,0,stat.S_IFDIR|0o755,100,2,0,[])
        file=(1000,1000,stat.S_IFREG|0o600,100,1,'hash',[])
        before={'d':directory,'f':file}
        for key in before:
            for i in range(7):
                row=list(before[key])
                row[i]=101
                self.assertEqual(allow(before,dict(before,**{key:tuple(row)})),(key,i)==('d',3))
        self.assertFalse(allow(before,{'d':directory}))
