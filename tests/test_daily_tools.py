from tests.fixtures import scratch
import io
import os
from pathlib import Path
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab import build
from scripts import jammy_daily_tools as tools
from scripts.collect import digest


class DailyToolsTests(unittest.TestCase):
    def fixture(self, name='bin/codex'):
        buf=io.BytesIO()
        with tarfile.open(fileobj=buf,mode='w:gz') as arc:
            item=tarfile.TarInfo(name)
            item.mode,item.size=0o755,4
            arc.addfile(item,io.BytesIO(b'demo'))
        return buf.getvalue()

    def test_package_guards(self):
        raw=self.fixture('../bad')
        with self.assertRaises((ValueError,RuntimeError)):
            tools.package(raw)
        with patch.object(tools.toolkit,'CODEX_SHA',digest(raw)):
            with self.assertRaises((ValueError,RuntimeError)):
                tools.package(raw)
        src=tools.program()
        self.assertIn("require(not os.path.lexists(str(dest))",src)
        self.assertIn("sha256(raw).hexdigest()==PIN",src)
        self.assertNotIn('extractall',src)
        self.assertNotIn('reboot',src)

    def test_new_only(self):
        raw=self.fixture()
        with patch.object(tools.toolkit,'CODEX_SHA',digest(raw)):
            spec,extra=tools.package(raw)
        with scratch(build.LAB.parent/'references') as d:
            folder=Path(d)
            home=folder/'.kirin-jammy-home-v1/ubuntu'
            home.mkdir(parents=True)
            (folder/'mains').mkdir()
            (folder/'mains/online').write_text('1')
            def rename(a,x,b,y,flags):
                self.assertEqual(flags,1)
                target=Path(os.fsdecode(y))
                self.assertFalse(target.exists())
                Path(os.fsdecode(x)).rename(target)
                return 0
            def require(ok,reason):
                if not ok:
                    raise ValueError(reason)
            sim=SimpleNamespace(path=os.path,walk=os.walk,fsync=os.fsync,umask=lambda m:None,
                                fchmod=lambda *a:None,fchown=lambda *a:None,chown=lambda *a:None,
                                sync=lambda:None,statvfs=lambda p:SimpleNamespace(f_bavail=20<<30,f_frsize=1))
            ns=dict(os=sim,sys=SimpleNamespace(argv=['','publish']),require=require,main=lambda cfg:None,
                    Path=Path,ANCHOR=folder,PIN=digest(raw),spec=spec,inp=io.BytesIO(raw+extra),
                    print=lambda *a,**kw:None)
            code=tools.CHECK.split('inp=sys.stdin.buffer')[0].replace('197392908',str(len(raw)))
            code=code.replace('/sys/class/power_supply',folder.as_posix())
            code=code.replace('    audit()\n','    pass\n')
            exec(code,ns)
            with patch('ctypes.CDLL',return_value=SimpleNamespace(renameat2=rename)):
                ns['kit']({})
                with self.assertRaisesRegex(ValueError,'bin exists'):
                    ns['kit']({})
            self.assertEqual((home/'bin/kirin-tools-v1/bin/codex').read_bytes(),b'demo')
            for key,sha in spec['files'].items():
                self.assertEqual(digest((home/'bin'/key).read_bytes()),sha)
