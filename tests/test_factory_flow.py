import ast
import json
import unittest
import uuid
from unittest.mock import patch, Mock
import io
import tempfile
from pathlib import Path
from lab import oem_compat
from probes.factory_readiness import reference
from scripts import factory_kit as kit, factory_prepare as prepare, kirin_packages as pkg
from scripts import partition_plan as gpt
from trial import factory_boot as boot


class FactoryFlow(unittest.TestCase):
    def setUp(self):
        self.before=oem_compat.headers(reference())
        self.after=gpt.plan(self.before,kit.SIZE//4096,reference(),48<<30)
        self.cfg=dict(disk='sdd',swap=str(uuid.uuid4()),data=str(uuid.uuid4()),
                      parts=reference(),anchor=2,bytes=kit.MEDIA[0],sha256=kit.MEDIA[1],
                      volume=str(uuid.uuid4()),recovery_parts=self.after)

    def test_maintenance_has_no_daily_account_dependencies(self):
        with patch.object(boot.split.daily.old.ram.native,'core',side_effect=AssertionError):
            entry,files=boot.maintenance(self.cfg)
        src=files[boot.ENTRY][1]
        self.assertIn(b'configure(create_password(), False)',src)
        self.assertIn(b'.kirin-factory22',src)
        self.assertIn(b'kirin_data_check',entry)
        self.assertIn(b'recovery_parts',src)
        for unused in (b'account()',b'.kirin-jammy-home',b'codex',b'kirin_daily',b'lab-only'):
            self.assertNotIn(unused,src+entry)
        self.assertIn('payload/usr/local/bin/kmaint',files)
        self.assertNotIn('shutdown',files)

    def test_first_login_is_local_and_precedes_init(self):
        entry,files=boot.independent(dict(self.cfg,parts=self.after))
        src=files[boot.ENTRY][1]
        self.assertIn(b'kirin_partition',entry)
        self.assertIn(b'kirin_jammy_login',entry)
        self.assertIn(b"open('/dev/tty1'",src)
        self.assertIn(b'    first_login()\n    enter()',src)
        self.assertLess(src.index(b"check(state()=='P'"),src.index(b'flag.unlink()'))
        self.assertNotIn(b'kmaint',src)
        self.assertNotIn(b'create_password()',files['radio.py'][1])
        self.assertEqual(len(files),4)

    def test_inventory_is_narrow_and_compatible(self):
        requests=prepare.requests()
        self.assertEqual(set(requests),set(pkg.pins()).union(prepare.vendor_radio.HISI)-{pkg.LIB+'busybox'})
        for sha,paths in requests.values():
            self.assertRegex(sha,'^[0-9a-f]{64}$')
            for path in paths:
                self.assertFalse(path.startswith(('/','home/','root/','data/')))
                self.assertNotIn('..',path)
        ast.parse(prepare.enroll_code(),feature_version=(3,7))
        self.assertTrue(prepare.enroll_code().endswith(b'print(json.dumps(inspect(),sort_keys=True))\n'))

    def test_disallow_reformatted_or_used_disks(self):
        for table in (oem_compat.headers(self.after),self.before[:28000]+bytes(len(self.before)-28000)):
            with self.assertRaises(ValueError):
                gpt.plan(table,kit.SIZE//4096,reference(),48<<30)
        self.assertEqual(self.after[7][1]*512,48<<30)
        self.assertEqual(self.after[4][1]//2048,349051)

    def test_other_capacities_and_network_choice(self):
        from scripts import factory_install as installer, partition_backup
        files,release=pkg.release({k:{'opt/'+k:(0o644,b'sample')} for k in pkg.VERSIONS})
        for mib in (244140, 487080, 976562):
            size=mib<<20
            delta=(size-kit.SIZE)//512
            parts=reference()
            parts[4][1]+=delta
            for row in parts[5:]:
                row[0]+=delta
            table=oem_compat.headers(parts,size=size)
            args=(files,release,table,self.cfg['data'],self.cfg['volume'],str(uuid.uuid4()))
            payload,info=kit.payload(*args,size=size,parts=parts)
            self.assertTrue(json.loads(payload['plan.json'][1])['internet'])
            self.assertEqual(info['new'][4][1],parts[4][1]-(48<<21))
            self.assertEqual(info['new'][5:7],parts[5:])
            env={'__name__':'test'}
            exec(prepare.worker(info),env)
            self.assertEqual(env['blocks']*4096,size)
            self.assertIn(str(size),partition_backup.sender(info['table'],size=size))
            self.assertGreater(partition_backup.recommended(parts[4][1]*512,0,parts),0)
            self.assertEqual(bool(installer.differences(dict(parts=parts,size=size,known_model=True))),delta!=0)
            with self.assertRaises(ValueError):
                kit.payload(*args,size=size+4096,parts=parts)
            offline,_=kit.payload(*args,size=size,parts=parts,internet=False)
            self.assertFalse(json.loads(offline['plan.json'][1])['internet'])
        self.assertTrue(installer.differences(dict(parts=reference(),size=kit.SIZE,known_model=False)))
        for auto in (True, False):
            _,out=boot.independent(dict(self.cfg,parts=self.after,internet=auto))
            self.assertEqual(b'ctrl in local.network' in out['radio.py'][1],not auto)
        self.assertIn(b'ctrl in local.network',boot.maintenance(self.cfg)[1]['radio.py'][1])

    def test_release_requires_all_debs_untampered(self):
        groups={k:{'opt/'+k:(0o644,b'sample')} for k in pkg.VERSIONS}
        files,plan=pkg.release(groups)
        args=(plan,self.before,self.cfg['data'],self.cfg['volume'],str(uuid.uuid4()))
        payload,info=kit.payload(files,*args)
        self.assertEqual(info['new'],self.after)
        self.assertEqual(set(payload)-set(files),{'plan.json','profile.py','kssh'})
        for change in (dict(files,**{'wifi.deb':(0o600,b'corrupt')}),
                       {k:v for k,v in files.items() if k!='usb.deb'}):
            with self.assertRaises(ValueError):
                kit.payload(change,*args)

    def test_binding_stable_after_json_roundtrip(self):
        data={'z':1,'a':2,'old':reference(),'new':self.after}
        args=('binding',data,[('jammy.squashfs',*kit.MEDIA)])
        self.assertEqual(prepare.enroll_code(args),prepare.enroll_code(json.loads(json.dumps(args,sort_keys=True))))
        self.assertEqual(prepare.worker(data),prepare.worker(json.loads(json.dumps(data,sort_keys=True))))
        self.assertNotEqual(prepare.worker(data),prepare.worker(dict(data,z=2)))
        ast.parse(prepare.enroll_code(args),feature_version=(3,7))

    def test_live_worker_guardrails(self):
        src=prepare.worker({})
        for token in (b'factory_lab_create',b'/dev/vda',b'upgrade.deb',b'jammy_lab_create',
                      b'def archived(',b'def install_menu(',b'def clone_root('):
            self.assertNotIn(token,src)
        for token in (b'slot in (0,5,8)',b'boot changed',b'AC power',b'check_layout',
                      b'preview altered GPT',b'rehearse()',b'started',b'check clock before resizing'):
            self.assertIn(token,src)
        self.assertLess(src.index(b'media_check()',src.index(b'def split()')),src.index(b'with write_access(5,'))
        self.assertLess(src.index(b'with write_access(5,'),src.index(b'with write_access(0,'))
        self.assertLess(src.index(b'with write_access(0,'),src.index(b'with write_access(8,'))
        self.assertLess(src.index(b'with write_access(5,'),src.index(b"call('resize2fs','-P'"))
        self.assertLess(src.index(b"'Data reserve'"),src.index(b"progress('shrink unmounted Data')"))

    def test_live_install_only_runs_ram_tools(self):
        src=prepare.worker({})
        self.assertNotIn(b"'chroot'",src)
        self.assertIn(b"call('dash','-n',str(dest))",src)
        self.assertIn(b"call('useradd','--prefix',str(target)",src)
        self.assertIn(b'user@1000.service.wants/kirin-speakers.service',src)
        self.assertIn(b"call('dpkg','--root='+str(target),'--no-triggers'",src)
        ns={'__name__':'test'}
        exec(src,ns)
        script=ns['FINISH_SCRIPT']
        self.assertIn(b'Before=display-manager.service',ns['FINISH_UNIT'])
        self.assertLess(script.index(b'dpkg --triggers-only --pending'),script.index(b'dpkg --audit'))
        self.assertLess(script.index(b'dpkg-query'),script.index(b'rm /etc/kirin/desktop-pending'))

    def test_offline_pending_allowlist(self):
        ns={'__name__':'test'}
        exec(prepare.worker({}),ns)
        ns.update(target=Path('target'),check=pkg.require)
        rows=['kirin-l420-'+name+' '+version+' install ok '+
              ('triggers-awaited' if name in ('wifi','desktop') else 'installed')
              for name,version in pkg.VERSIONS.items()]
        rows += [name+' 1 install ok triggers-pending' for name in
                 ('desktop-file-utils','gnome-menus','libglib2.0-0','mailcap')]
        def verify(lines):
            ns['call']=Mock(return_value='\n'.join(lines).encode())
            ns['package_state']({'versions':pkg.VERSIONS})
        verify(rows)
        for bad in [rows[:-1],rows[1:],rows+['another 1 install ok triggers-pending'],
                    rows+['broken 1 install ok unpacked']]:
            with self.assertRaises(ValueError):
                verify(bad)

    def test_driver_inspection_cannot_stage(self):
        code=prepare.driver_check()
        ast.parse(code,feature_version=(3,7))
        for token in (b'/dev/sdd',b'os.link(',b'mkstemp(',b'def stage(',b'write_bytes('):
            self.assertNotIn(token,code)
        self.assertIn(b'sorted(set(requested)-set(assets))',code)

    def test_uos_sudo_trailer_is_strict(self):
        from scripts.factory_install import stock_reply
        for row in (b'[]',b'{"result": 1}',b'KIRIN-STAGED'):
            for suffix in (b'',b'\n',b'\nVerification successful\n'):
                self.assertEqual(stock_reply(row+suffix),row)
        for msg in (b'',b'Verification successful',b'[]\n[]',b'[]\nunknown',b'\nKIRIN-STAGED',
                    b'[]\nVerification successful\nVerification successful'):
            with self.assertRaises(ValueError):
                stock_reply(msg)

    def test_export_is_read_only_and_packed_enrollment_retains_guards(self):
        src=prepare.driver_check(True)
        ast.parse(src,feature_version=(3,7))
        self.assertIn(b'print(json.dumps(assets))',src)
        for token in (b'/dev/sdd',b'os.link(',b'def stage(',b'write_bytes('):
            self.assertNotIn(token,src)
        rec=dict(binding='a',stock={},items=[],supplement=prepare.PACK_SHA)
        for source in (prepare.enroll_code(packed=True),prepare.staging_code(rec)):
            ast.parse(source,feature_version=(3,7))
            self.assertIn(b'\nrequested={}\n',source)
            self.assertIn(b'vendor_files() if requested else {}',source)
            self.assertIn(b"report()['status']=='sample_match_only'",source)
            self.assertIn(b'target changed',source)
            self.assertNotIn(b'hwaudioservice-alt',source)
        with self.assertRaises(ValueError):
            prepare.staging_code(dict(rec,supplement='wrong'))
        del rec['supplement']
        self.assertIn(b'hwaudioservice-alt',prepare.staging_code(rec))

    def test_supplement_equivalence_and_digest_rejection(self):
        from scripts import factory_install as controller
        name=pkg.SOUND+'config.xml'
        raw={name:b'test\n','vendor/test':b'firmware'}
        hashes={k:(pkg.digest(v),[k]) for k,v in raw.items()}
        args=Mock(from_uos=False,supplement=None)
        with tempfile.TemporaryDirectory(dir=pkg.ROOT) as tmp, patch.object(controller,'ROOT',Path(tmp)), \
                patch.object(prepare,'requests',return_value=hashes),patch.object(prepare,'STOCK_AUDIO',{name:hashes[name][0]}), \
                patch.object(pkg,'pins',return_value={name:pkg.digest(b'test')}):
            dest=Path(tmp)/prepare.PACK_NAME
            self.assertIsNone(controller.select_pack(args))
            blob=prepare.pack_bytes(raw)
            self.assertEqual(prepare.pack_bytes(dict(reversed(raw.items()))),blob)
            for change in ({name:b'test\n'},dict(raw,extra=b'x'),dict(raw,**{name:b'test\n\n'})):
                with self.assertRaises(ValueError):
                    prepare.pack_bytes(change)
            with patch.object(prepare,'PACK_SHA',pkg.digest(blob)):
                prepare.save_pack(dest,raw)
                prepare.save_pack(dest,raw)
                self.assertEqual(controller.select_pack(args),raw)
                self.assertEqual(prepare.driver_bytes(raw)[name],b'test')
                self.assertEqual(raw[name],b'test\n')
                args.supplement=dest
                self.assertEqual(controller.select_pack(args),raw)
                dest.write_bytes(blob+b'extra')
                with self.assertRaises(ValueError):
                    controller.select_pack(args)
                with self.assertRaises(ValueError):
                    prepare.save_pack(dest,raw)
                self.assertEqual(dest.read_bytes(),blob+b'extra')
                args.supplement=None
                with self.assertRaises(ValueError):
                    controller.select_pack(args)
                args.from_uos=True
                self.assertIsNone(controller.select_pack(args))

    def test_enrolled_worker_is_standalone(self):
        ns={'__name__':'verification'}
        exec(prepare.worker({'table':'test'}),ns)
        for name in ('idle','protect','write_access','media_check','rehearse','offline','session'):
            self.assertTrue(callable(ns[name]))
        self.assertEqual(ns['blocks']*4096,kit.SIZE)
        self.assertEqual(ns['SIZE'],48<<30)

    def test_staging_receiver_checks_digest_and_publishes_menu_last(self):
        from trial import factory_uos
        state={'hardware':'test'}
        binding=pkg.digest(json.dumps(state).encode())
        chunks=[('jammy.squashfs',b'example'),('kirin-factory-ram.gz',b'ram'),
                ('kirin-factory-root.gz',b'root'),('kirin-factory-base.gz',b'boot'),
                ('grub/custom.cfg',b'menu')]
        items=[[name,len(content),pkg.digest(content)] for name,content in chunks]
        stream=b''.join(data for _,data in chunks)
        for contents in (stream,stream[:-1],stream+b'extra',b'bad'+stream[3:]):
            with self.subTest(size=len(contents)), tempfile.TemporaryDirectory(dir=pkg.ROOT) as tmp:
                root=Path(tmp)
                (root/'boot/grub').mkdir(parents=True)
                (root/'data/root').mkdir(parents=True)
                env=dict(vars(factory_uos),Path=lambda name: root/name.lstrip('/'),
                         sys=Mock(stdin=Mock(buffer=io.BytesIO(contents))),stock={},binding=binding,
                         items=items,inspect=lambda:state,subprocess=Mock(),hashlib=pkg.hashlib,
                         json=json,os=Mock(wraps=factory_uos.os))
                env['os'].umask=Mock()
                env['os'].sync=Mock()
                stage=type(factory_uos.stage)(factory_uos.stage.__code__,env)
                with patch('builtins.print'):
                    if contents==stream:
                        stage()
                        self.assertEqual((root/'boot/grub/custom.cfg').read_bytes(),b'menu')
                        self.assertEqual((root/'data/root/.kirin-factory22/jammy.squashfs').read_bytes(),b'example')
                        env['subprocess'].run.assert_called_once()
                    else:
                        with self.assertRaises(SystemExit):
                            stage()
                        self.assertFalse((root/'boot/grub/custom.cfg').exists())

    def test_vendor_client_libraries_required_without_generic_client(self):
        libs=['libnl-3.so.200','libnl-genl-3.so.200','libnl-route-3.so.200','libpcsclite.so.1']
        rows=[('usr/sbin/wpa_supplicant',b'not a vendor client',None)]
        for name in libs:
            prefix='usr/lib/aarch64-linux-gnu/'+name
            rows.extend([(prefix,None,name+'.0'),(prefix+'.0',b'test',None)])
        rows.extend([('usr/lib/firmware/regulatory.db'+suffix,b'rules',None) for suffix in ('','.p7s')])
        with patch.object(boot.net,'package_files',return_value=rows):
            items=boot.support_libraries()
            self.assertEqual(len(items),6)
            self.assertEqual([k.split('/')[-1] for k in items if k.startswith('opt/')],libs)
            self.assertNotIn('usr/sbin/wpa_supplicant',items)
        with patch.object(boot.net,'package_files',return_value=rows[2:]):
            with self.assertRaises(KeyError):
                boot.support_libraries()

    def test_unrecognized_boot_menu_stops(self):
        with self.assertRaises(ValueError):
            boot.menu(b'set default=2\n',self.cfg['data'],self.cfg['volume'])
