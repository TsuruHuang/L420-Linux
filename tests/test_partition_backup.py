from tests.fixtures import scratch
import hashlib
import io
from pathlib import Path
import struct
import json
import shlex
import unittest
from unittest.mock import patch, Mock

import zstandard
from scripts import partition_backup as b


class ArchiveTest(unittest.TestCase):
    def test_adaptive_capacity(self):
        sizes=[8<<30,700<<20,26<<20]
        estimate=b.recommended(70<<30,1375035392)
        self.assertTrue(16<<30 < b.budget(sizes) < 17<<30 < estimate < 100<<30)
        self.assertGreater(b.recommended(120<<30,1375035392),estimate)
        report=Mock(return_value=json.dumps(sizes).encode())
        with patch.object(b.shutil,'disk_usage',return_value=Mock(free=101<<30)) as free:
            b.plan_space(None,'0'*64,estimate,report)
            report.assert_not_called()
            free.return_value.free=18<<30
            b.plan_space(None,'0'*64,estimate,report)
            report.assert_called_once()
            free.return_value.free=16<<30
            with self.assertRaises(b.CapacityError):
                b.plan_space(None,'0'*64,estimate,report)
            free.return_value.free=7<<30
            with self.assertRaises(b.CapacityError):
                b.plan_space(None,'0'*64,estimate,report)
            self.assertEqual(report.call_count,2)

    def test_measurement_rejects_invalid_reports_and_low_space_during_transfer(self):
        for row in ([],[1,2],[1,2,3,4],[1,False,1],[1,2,0],[1,2,1<<40],[-1,2,3]):
            with self.assertRaises(ValueError):
                b.budget(row)
        with patch.object(b.shutil,'disk_usage',return_value=Mock(free=b.RESERVE+b.META_ALLOWANCE)), \
                patch.object(b,'seal') as seal:
            with self.assertRaises(b.CapacityError):
                b.receive(io.BytesIO(struct.pack('>I',8)),None,5,100)
            seal.assert_not_called()

    def test_measuring_sender_only_returns_lengths(self):
        program=shlex.split(b.sender('0'*64,measure=True))[-2]
        body=program[program.index('import contextlib'):]
        self.assertNotIn('sys.stdout.buffer',body)
        chunks=[b'a'*87,b'b'*32,b'c'*11]
        processes=[]
        for payload in [b'',*chunks]:
            proc=Mock(stdout=io.BytesIO(payload))
            proc.__enter__=Mock(return_value=proc)
            proc.__exit__=Mock(return_value=False)
            proc.wait.return_value=0
            processes.append(proc)
        offline,output=Mock(),Mock()
        fake=Mock(DEVNULL=None)
        fake.Popen.side_effect=processes
        env=dict(hashlib=hashlib,struct=struct,subprocess=fake,offline=offline,json=json,
                 check=b.check,print=output,open=lambda *a,**k:io.BytesIO())
        exec(body,env)
        output.assert_called_once_with(json.dumps([len(c)+40 for c in chunks]))
        self.assertEqual(offline.call_count,6)

    def test_roundtrip_and_incomplete(self):
        raw = b'x'*1080+b'\x53\xef'+b'\0'*(30<<20)
        chunk = zstandard.ZstdCompressor(write_checksum=True).compress(raw)
        wire = struct.pack('>I', len(chunk))+chunk+bytes(4)+hashlib.sha256(chunk).digest()
        with scratch(b.HERE/'references') as root:
            folder = Path(root)
            info = b.receive(io.BytesIO(wire),folder,5,len(raw))
            output = io.BytesIO()
            b.unpack(folder,info,output)
            self.assertEqual(output.getvalue(),raw)
            with self.assertRaises(ValueError):
                b.unpack(folder,dict(info,size=len(raw)+1))
            with self.assertRaises(ValueError):
                b.unpack(folder,dict(info,sha256='0'*64))
            with self.assertRaises(ValueError):
                b.receive(io.BytesIO(wire[:-1]),folder,2,len(raw))
            with self.assertRaises(FileExistsError):
                b.receive(io.BytesIO(wire),folder,5,len(raw))

    def test_no_device_writes(self):
        for name in ('resize2fs','sfdisk','mkfs','mount ','reboot','r+b'):
            self.assertNotIn(name,b.SENDER)
        self.assertIn("'-ra'",b.SENDER)
        self.assertEqual(b.ORDER,(5,2,1))
