from tests.fixtures import scratch
import io
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab import build, home_check, partition_split as lab
from scripts import partition_plan as plan, partition_ram as controller
from scripts.collect import digest
from trial import partition_ram_build as boot


class PartitionTests(unittest.TestCase):
    def test_tagged_table_with_uos_session_trailer(self):
        ok = b'KIRIN-GPT '+digest(b'table').encode()+b'\n'
        with patch.object(plan, 'archived', return_value=b'table'):
            controller.verify_table(lambda cmd: ok+b'session closed\n')
            for data in (b'', ok+ok, ok+b'KIRIN-GPT bad', ok[10:], b'KIRIN-GPT '+b'0'*64):
                with self.assertRaises(ValueError):
                    controller.verify_table(lambda cmd: data)

    def test_offline_only(self):
        probe = (build.LAB.parent/'probes/partition-offline.py').read_text(encoding='utf8')
        compile(probe, 'check', 'exec')
        for required in ('kirin_data_check', 'kirin_daily', "['/usr/sbin/e2fsck','-fn'",
                         'mountinfo', 'GPT mismatch', 'Data still mounted', 'guard[\'check_layout\']'):
            self.assertIn(required, probe)
        for forbidden in ('resize2fs','reboot','mkfs','r+b','sfdisk','--repair'):
            self.assertNotIn(forbidden, probe)

    def test_preserve_slots(self):
        raw = lab.synthetic(lab.ORIGINAL)
        new = plan.plan(raw, lab.BLOCKS, lab.ORIGINAL, lab.SMALL)
        self.assertEqual(new[:4]+new[5:7], lab.ORIGINAL[:4]+lab.ORIGINAL[5:])
        self.assertEqual(new[4][0], lab.ORIGINAL[4][0])
        self.assertEqual(new[7][1]*512, lab.SMALL)
        self.assertEqual(plan.geometry(lab.synthetic(new), lab.BLOCKS), new)
        with self.assertRaises(ValueError):
            plan.plan(lab.synthetic(new), lab.BLOCKS, new, lab.SMALL)

    def test_reject_corruption_and_unit_errors(self):
        raw = lab.synthetic(lab.ORIGINAL)
        for offset in (510, plan.B+16, 2*plan.B+32, 6*plan.B+96, 10*plan.B+8):
            broken = bytearray(raw)
            broken[offset] ^= 1
            with self.assertRaises(ValueError):
                plan.geometry(bytes(broken), lab.BLOCKS)
        for size in (-1, 0, 4096, 384*plan.MIB):
            with self.assertRaises(ValueError):
                plan.plan(raw, lab.BLOCKS, lab.ORIGINAL, size)
        with self.assertRaises(ValueError):
            plan.geometry(raw, lab.BLOCKS*8)
        with self.assertRaises(ValueError):
            plan.plan(raw, lab.BLOCKS, lab.ORIGINAL[::-1], lab.SMALL)

    def test_ram_login(self):
        stub = (b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
                b'    /bin/busybox reboot -f\n Returning to firmware.')
        cfg = dict(home_check.SPEC, bytes=456, sha256='0'*64)
        with patch.object(boot.daily.old.ram.native, 'core', return_value=(stub, {})):
            entry, files = boot.parts(cfg, b'')
            _, daily = boot.daily.parts(cfg, b'')
        self.assertIn(b'kirin_data_check', entry)
        for name in ('radio.py', 'payload/usr/local/bin/wifi', 'payload/usr/local/lib/kirin/lease'):
            self.assertEqual(files[name], daily[name])
        self.assertNotIn('shutdown', files)
        src = files[boot.KEY][1]
        for forbidden in (b"'rw,", b'--lazy', b'def publish(', b'root/.ssh', b'--bind\',str(profile',
                          b'losetup', b'dummy-virt', b'lab-check', b'kirin-daily.gz'):
            self.assertNotIn(forbidden, src+entry)
        for wanted in (b'configure(previous, True)', b'ro,noload', b'home must be in RAM',
                       b"('','1','2','3','4','5','6','7')"):
            self.assertIn(wanted, src)
        self.assertNotIn(b'sshd', src+entry)
        self.assertIn(b'sshd -De', boot.SSH)

    def test_maintenance_menu_atomic_and_reversible(self):
        base = (b"menuentry 'Ubuntu 22.04 Daily' 'kirin-daily' {\n linux /vmlinuz "+
                boot.daily.FLAGS.encode()+b"\n initrd /kirin-ubuntu-net.gz /kirin-daily.gz\n}\n"
                b"menuentry 'Ubuntu 24.04 GNOME Desktop' {\n linux /vmlinuz ro noresume test\n}\n")
        after = controller.menu(base)
        self.assertTrue(after.startswith(base))
        def desc(raw):
            return dict(size=len(raw), sha256=digest(raw))
        addon = b'test'*500
        keep = {k:digest(k.encode()) for k in ('kirin-ubuntu-net.gz', 'kirin-reserve.gz',
                                                'kirin-daily.gz', 'kirin-station.gz')}
        spec = dict(keep=keep, before=desc(base), image=desc(addon), menu=desc(after))
        with scratch(build.LAB.parent/'references') as temp:
            directory = Path(temp)
            (directory/'grub').mkdir()
            menu = directory/'grub/custom.cfg'
            menu.write_bytes(base)
            (directory/'ac').mkdir()
            (directory/'ac/online').write_text('1')
            for k in keep:
                (directory/k).write_bytes(k.encode())
            script = controller.host.remote_program('partition-ram').split('if __name__')[0]
            ns = {}
            exec(script.replace('/boot',directory.as_posix()).replace('/sys/class/power_supply',
                                                                       directory.as_posix()),ns)
            ns.update(checked_stock=lambda _:None, check_menu=lambda _:None, sync_directory=lambda _:None,
                      print=lambda *args, **kw:None, os=SimpleNamespace(path=os.path, fdopen=os.fdopen,
                      fsync=os.fsync, link=os.link, unlink=os.unlink, replace=os.replace,
                      statvfs=lambda _:SimpleNamespace(f_bavail=1<<30, f_frsize=1)))
            def run(mode, data=b''):
                ns['apply'](mode, spec, io.BytesIO(data))
            with self.assertRaises(ValueError):
                run('install',addon+after[:-1])
            self.assertEqual(menu.read_bytes(), base)
            self.assertFalse((directory/'kirin-data-check.gz').exists())
            run('install',addon+after)
            run('verify')
            with self.assertRaises(ValueError):
                run('install',addon+after)
            run('remove')
            self.assertEqual(menu.read_bytes(), base)
            self.assertFalse((directory/'kirin-data-check.gz').exists())
