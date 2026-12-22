from tests.fixtures import scratch
import contextlib
import inspect
import runpy
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid
import struct
from zlib import crc32

from lab import build, home_check, partition_split as lab, vm
from scripts import partition_plan as plan, partition_ram, partition_stage
from trial import split_build as boot, split_table, stage_root


class InstallTests(unittest.TestCase):
    def test_staged_desktop_requires_compiled_idle_policy(self):
        def validate(ok, msg):
            if not ok:
                raise ValueError(msg)
        with scratch(build.LAB.parent/'references') as tmp, \
                patch.object(stage_root,'check',validate,create=True), patch.object(stage_root,'cmd') as cmd:
            target=Path(tmp).resolve()
            folder=target/'usr/share/glib-2.0/schemas'
            folder.mkdir(parents=True)
            (folder/'gschemas.compiled').write_bytes(b'stock')
            with self.assertRaises(ValueError):
                stage_root.compile_desktop_defaults(target)
            cmd.assert_not_called()
            (folder/'99_kirin.gschema.override').write_text('[org.gnome.desktop.session]\nidle-delay=0\n')
            cmd.side_effect=[b'',b'uint32 300']
            with self.assertRaisesRegex(ValueError,'idle-delay'):
                stage_root.compile_desktop_defaults(target)
            cmd.reset_mock()
            cmd.side_effect=[b'',b'uint32 0',b'false']
            stage_root.compile_desktop_defaults(target)
            self.assertEqual(cmd.call_args_list[0].args,('/usr/bin/glib-compile-schemas',str(folder)))
            for call in cmd.call_args_list[1:]:
                self.assertIn('GSETTINGS_BACKEND=memory',call.args)
                self.assertIn(str(folder),call.args)
        self.assertIn('compile_desktop_defaults(root)',inspect.getsource(stage_root.profile))

    def test_independent_ssh_scope(self):
        helper=(build.LAB.parent/'trial/partition_ssh.sh').read_bytes().replace(b'\r\n',b'\n')
        for field in (b'kirin_partition',b'/dev/sdd8 ext4',b'jammy-independent-1',b'/run/kirin-ssh/host',
                      b'cmp -s authorized_keys',b'sshd -t',b'sshd -De',b'test -t 0',b'--check'):
            self.assertIn(field,helper)
        self.assertLess(helper.index(b'sshd -t'),helper.index(b'sshd -De'))
        for action in (b'systemctl enable',b'systemctl start',b'--setrw',b'reboot',b'PasswordAuthentication yes'):
            self.assertNotIn(action,helper)
        path=build.LAB.parent/'trial/partition_repair.py'
        repair=runpy.run_path(str(path))
        self.assertEqual(set(repair['original']+repair['added']),set(partition_stage.jammy_check_build.MASKS.split()))
        self.assertNotIn('NetworkManager.service',repair['added'])
        self.assertNotIn('kirin-lease.service',repair['added'])

    def test_health_reports_kernel_count_without_network_calls(self):
        status=runpy.run_path(str(build.LAB.parent/'probes/partition-health.py'))
        with scratch(build.LAB.parent/'references') as tmp:
            proc=Path(tmp)
            (proc/'meminfo').write_text('MemAvailable: 2048000 kB\n')
            (proc/'vmstat').write_text('oom_kill 7\n')
            for i,name in enumerate(('systemd-network','networkctl','NetworkManager','gnome-shell')):
                task=proc/str(i+1)
                task.mkdir()
                (task/'comm').write_text(name+'\n')
            self.assertEqual(status['snapshot'](proc),(2000,7,2))
            (proc/'vmstat').write_text('')
            self.assertEqual(status['snapshot'](proc),(2000,None,2))

    def test_staging_keeps_daily_policy(self):
        stub=(b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
              b'    /bin/busybox reboot -f\n Returning to firmware.')
        cfg=dict(home_check.SPEC,bytes=42,sha256='0'*64)
        with patch.object(boot.daily.old.ram.native,'core',return_value=(stub,{})):
            entry,files=boot.maintenance.parts(cfg,b'')
            _,daily=boot.daily.parts(cfg,b'')
        key=boot.daily.KEY
        helper=partition_stage.configure(boot.maintenance.pack(entry,files))
        self.assertIn(b'[org.gnome.desktop.session]\nidle-delay=0\n',
                      files['payload/usr/share/glib-2.0/schemas/99_kirin.gschema.override'][1])
        def policy(src):
            return src[src.index(b'    for unit in ('):src.index(b'    setup_account(password)') if
                       b'    setup_account(password)' in src else src.index(b"    cmd('mount','--bind','/dev'")]
        self.assertEqual(policy(helper),policy(daily[key][1]))
        self.assertIn(b'LP_NUM_THREADS=3',helper)
        self.assertNotIn(b'chroot',helper)
        for unit in ('systemd-networkd.service','systemd-networkd.socket','systemd-networkd-wait-online.service',
                     'dbus-org.freedesktop.network1.service','networkd-dispatcher.service'):
            self.assertIn(unit.encode(),helper)
            damaged=dict(files)
            damaged[key]=(0o600,files[key][1].replace(unit.encode(),b'missing'))
            with self.assertRaises(ValueError):
                partition_stage.configure(boot.maintenance.pack(entry,damaged))

    def setUp(self):
        self.old=lab.ORIGINAL
        self.raw=lab.synthetic(self.old)
        self.new=plan.plan(self.raw,lab.BLOCKS,self.old,lab.SMALL)
        self.guid=str(uuid.UUID(bytes_le=vm.guid('Ubuntu')))

    def test_sfdisk_request(self):
        dump='label: gpt\nsector-size: 4096\ndevice: /dev/vda\nunit: sectors\n'
        for i,(start,size) in enumerate(self.old,1):
            dump+=f'/dev/vda{i} : start= {start//8}, size= {size//8}, type=foo, name="row{i}"\n'
        def request(text,parts):
            return split_table.request(text,'/dev/vda',self.old,parts,self.guid)
        result=request(dump,self.new).decode().splitlines()
        self.assertEqual(result[:-1],dump.replace('size= 98304','size= 73728').splitlines())
        self.assertIn('start=76032, size=24576',result[-1])
        for text,parts in ((dump.replace('4096','512'),self.new),(dump,self.old),
                           (dump.replace('98304','98305'),self.new),(dump,self.new[::-1])):
            with self.assertRaises(ValueError):
                request(text,parts)

    def test_protect_other_slots(self):
        raw=bytearray(lab.synthetic(self.new))
        def update():
            raw[6*4096:10*4096]=raw[2*4096:6*4096]
            for pos in (4096,40960):
                struct.pack_into('<I',raw,pos+16,0)
                struct.pack_into('<I',raw,pos+88,crc32(raw[8192:24576]))
                struct.pack_into('<I',raw,pos+16,crc32(raw[pos:pos+92]))
        struct.pack_into('72s',raw,8192+128*7+56,'KirinUbuntu'.encode('utf-16-le'))
        update()
        ns=dict(work=Path('.'),contextlib=contextlib,check=plan.require)
        source=(build.LAB.parent/'trial/split_apply.py').read_text(encoding='utf8')
        exec(inspect.getsource(plan).split('def archived(')[0]+source,ns)
        ns['blocks']=lab.BLOCKS
        ns['compare_tables'](self.raw,raw,self.new,self.guid)
        raw[8192+128*5+48]^=1
        update()
        self.assertEqual(plan.geometry(raw,lab.BLOCKS),self.new)
        with self.assertRaises(ValueError):
            ns['compare_tables'](self.raw,raw,self.new,self.guid)
        self.assertNotIn('mkfs',source)
        self.assertNotIn('reboot',source)

    def test_native_root(self):
        stub=(b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n'
              b'    /bin/busybox reboot -f\n Returning to firmware.')
        cfg=dict(home_check.SPEC,bytes=42,sha256='0'*64,volume=self.guid,parts=self.new)
        with patch.object(boot.daily.old.ram.native,'core',return_value=(stub,{})):
            entry,files=boot.maintenance.parts(cfg,b'')
        with patch.object(boot.maintenance,'parts',return_value=(entry,files)):
            head,root=boot.root_parts(cfg,b'')
        self.assertIn(b'kirin_partition',head)
        self.assertEqual(root['radio.py'],files['radio.py'])
        for word in (b'losetup',b'kirin_daily',b"spec['data']",b'/dev/sdd5',b'ram_login'):
            self.assertNotIn(word,head+root[boot.daily.KEY][1]+root['layout.py'][1])

    def test_menu(self):
        old=partition_ram.menu(
            b"menuentry 'Ubuntu 22.04 Daily' 'kirin-daily' {\n linux /vmlinuz "+
            boot.daily.FLAGS.encode()+b"\n initrd /kirin-ubuntu-net.gz /kirin-daily.gz\n}\n"
            b"menuentry 'Ubuntu 24.04 GNOME Desktop' {\n linux /vmlinuz ro noresume rdinit=/reserve-init\n"
            b" initrd /kirin-ubuntu-net.gz /kirin-reserve.gz\n}\n")
        interim,final=boot.menus(old)
        self.assertTrue(interim.startswith(old))
        self.assertIn(b'Ubuntu Recovery RAM',interim)
        self.assertNotIn(b'kirin_recovery',final)
        self.assertIn(b'Ubuntu 22.04 Independent',final)
        self.assertIn(b'rdinit=/station8-init',final)
        self.assertIn(b'/kirin-check8.gz',final)
        self.assertIn(b'/kirin-daily.gz /kirin-daily8.gz',final)
        self.assertNotIn(b'set default',final)
