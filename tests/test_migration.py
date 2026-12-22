"""Only disposable bytes, synthetic GPT layouts and private in-memory boot layers."""
from tests.fixtures import scratch
import gzip
import hashlib
import io
import json
import stat
import struct
import unittest
from unittest.mock import patch
import uuid

import zstandard

from lab import oem_compat as lab
from lab.build import Cpio
from scripts import migration_backup as backup, migration_control, migration_plan as plan
from scripts import partition_backup as archive
from trial import migration_copy as copy


class MoveTests(unittest.TestCase):
    def test_boundaries(self):
        with patch.object(lab,'SIZES',plan.OLD):
            old=lab.headers()
        new=plan.proposed(old,plan.FULL)
        self.assertEqual(plan.gpt.geometry(new,plan.BLOCKS),plan.layout(plan.FULL))
        self.assertEqual(old[:4096],new[:4096])
        for n in range(8):
            at=8192+n*128
            self.assertEqual(old[at:at+32],new[at:at+32])
            self.assertEqual(old[at+48:at+128],new[at+48:at+128])
        self.assertEqual(old[8192:8192+3*128],new[8192:8192+3*128])
        for profile,order in ((plan.FULL,[6,8,5]),(plan.LIMITED,[8])):
            jobs=copy.moves(plan.layout(plan.OLD),plan.layout(profile))
            self.assertEqual([j[0] for j in jobs],order)
        with self.assertRaises(ValueError):
            plan.proposed(new,plan.FULL)
        bad=bytearray(old)
        bad[-4096+16]^=1
        with self.assertRaises(ValueError):
            plan.proposed(bytes(bad),plan.FULL)

    def test_swap(self):
        header=bytearray(4096)
        header[1036:1052]=uuid.uuid4().bytes
        struct.pack_into('<III',header,1024,1,4194047,0)
        header[-10:]=b'SWAPSPACE2'
        target=copy.swapped_header(bytes(header),16383<<20,8<<30)
        self.assertEqual(target[:1028],header[:1028])
        self.assertEqual(target[1032:],header[1032:])
        self.assertEqual(struct.unpack_from('<I',target,1028)[0],2097151)
        header[-10:]=b'S1SUSPEND\x00'
        with self.assertRaises(ValueError):
            copy.swapped_header(bytes(header),16383<<20,8<<30)

    def test_overlap_and_interruption(self):
        before=b''.join(bytes([k])*4096 for k in range(64))
        buf=bytearray(before)
        job=(5,9*4096,4096,47*4096)
        def read(pos,n):
            return buf[pos:pos+n]

        def write(pos,data):
            buf[pos:pos+len(data)]=data
            return len(data)

        def stop(*args):
            raise RuntimeError('simulated interruption')

        with self.assertRaises(RuntimeError):
            copy.transfer(read,write,lambda:None,job,stop,4096,4*4096)
        self.assertEqual(buf[9*4096:],before[9*4096:])
        buf[:]=before
        with self.assertRaises(ValueError):
            copy.transfer(read,lambda pos,data:len(data),lambda:None,job,stop,4096,4*4096)
        with self.assertRaises(ValueError):
            copy.transfer(read,write,lambda:None,job,stop,4096,9*4096)
        result=copy.transfer(read,write,lambda:None,job,lambda *_:None,4096,4*4096)
        source=before[9*4096:56*4096]
        self.assertEqual(buf[4096:48*4096],source)
        self.assertEqual(result,hashlib.sha256(source).hexdigest())
        self.assertEqual(buf[48*4096:],before[48*4096:])

    def test_overlay(self):
        key='etc/kirin/preview.json'
        entry=b'#!/bin/sh\nexit 0\n'
        old=dict(disk='sdd',parts=plan.layout(plan.OLD),volume='synthetic')
        bundle=plan.tar_bytes({key:(0o600,json.dumps(old).encode())})
        c=Cpio()
        c.add('system.tar',bundle,stat.S_IFREG|0o600)
        c.add('test-init',entry)
        c.add('TRAILER!!!',mode=0)
        updated=plan.retarget(gzip.compress(c.raw),plan.layout(plan.FULL))
        files=plan.members(updated)[1]
        self.assertEqual(files['test-init'][1],entry)
        new=dict(old,parts=plan.layout(plan.FULL))
        self.assertEqual(files['system.tar'][1],plan.tar_bytes({key:(0o600,json.dumps(new,sort_keys=True).encode())}))

    def test_archive_only_and_preview(self):
        for collect in (True,False):
            body=backup.source({},collect)
            self.assertNotIn(b'--setrw',body)
            self.assertNotIn(b'mkswap',body)
            self.assertNotIn(b"'resize2fs','-P',device",body)
            self.assertEqual(b"'e2image','-ra'" in body or b"'/usr/sbin/e2image','-ra'" in body,collect)
        preview=migration_control.assemble({}, {}, False)
        for op in (b'--setrw',b'os.pwrite(',b'launch()',b'os.replace('):
            self.assertNotIn(op,preview)
        apply=migration_control.assemble({}, {}, True)
        self.assertNotIn(b'mkfs',apply)
        self.assertNotIn(b'mkswap',apply)
        self.assertNotIn(b'swapon',apply)
        self.assertIn(b'os.O_EXCL',apply)
        self.assertLess(apply.rindex(b'        inspect()'),apply.rindex(b'launch()'))

    def test_encrypted_roundtrip(self):
        with scratch(archive.HERE/'references') as folder:
            from pathlib import Path
            ref=Path(folder)
            for n in backup.ORDER:
                identity=uuid.uuid4()
                data=bytearray(4096*2)
                if n==1:
                    data[510:512]=b'\x55\xaa'
                    data[82:90]=b'FAT32   '
                    data[11:13]=b'\x00\x10'
                else:
                    data[1080:1082]=b'\x53\xef'
                    data[1128:1144]=identity.bytes
                    struct.pack_into('<I',data,1028,2)
                data[-1]=n
                blob=zstandard.ZstdCompressor(write_checksum=True).compress(data)
                wire=struct.pack('>I',len(blob))+blob+bytes(4)+hashlib.sha256(blob).digest()
                spec=archive.receive(io.BytesIO(wire),ref,n,len(data))
                self.assertEqual(backup.verify_volume(ref,spec,{str(n):str(identity)}),hashlib.sha256(data).hexdigest())
                restored=io.BytesIO()
                archive.unpack(ref,spec,restored)
                self.assertEqual(restored.getvalue(),data)
