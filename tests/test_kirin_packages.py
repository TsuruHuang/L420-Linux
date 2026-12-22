import io
import tarfile
import unittest
from unittest.mock import patch

from lab import kirin_packages as lab
from scripts import kirin_packages as pkg, kirin_update as update
from trial.independent.package_guard import shared_rows


class PackageTests(unittest.TestCase):
    def test_project_modules_do_not_require_drivers(self):
        with patch.object(pkg,'collect',side_effect=AssertionError):
            result = pkg.components()
        self.assertEqual(set(result),set(pkg.VERSIONS)-{'device'})
        for files in result.values():
            for name in files:
                self.assertFalse(name.startswith(('home/', 'boot/', 'root/', 'vendor/')))
                self.assertNotIn('authorized_keys',name)
                self.assertNotIn('online.json',name)
        self.assertIn('usr/local/bin/wifi',result['wifi'])
        self.assertIn(pkg.EXTDIR+'extension.js',result['wifi'])
        self.assertIn(b"['/','ext4']",result['wifi'][pkg.LIB+'lease'][1])
        self.assertIn(b'ConditionPathExists=/etc/kirin/online.json',
                      result['wifi'][pkg.SYSTEM+'kirin-online.service'][1])
        self.assertNotIn('etc/pulse/default.pa',result['sound'])

    def test_refuse_modified_or_unexpected_device_file(self):
        for files in ({}, {'etc/shadow':b'fake'},dict.fromkeys(pkg.pins(),b'wrong')):
            with self.assertRaises(ValueError):
                pkg.components(files)

    def test_native_deb_no_scripts_and_contents(self):
        for group,files in pkg.components().items():
            raw = pkg.deb(group,files,pkg.VERSIONS[group])
            self.assertEqual(raw,pkg.deb(group,files,pkg.VERSIONS[group]))
            self.assertEqual(raw[:8],b'!<arch>\n')
            parts = {}
            pos = 8
            while pos < len(raw):
                header = raw[pos:pos+60]
                size = int(header[48:58])
                parts[header[:16].strip()] = raw[pos+60:pos+60+size]
                pos += 60+size+(size%2)
            self.assertEqual(parts[b'debian-binary'],b'2.0\n')
            with tarfile.open(fileobj=io.BytesIO(parts[b'control.tar.gz'])) as control:
                self.assertLessEqual(set(control.getnames()),{'./control','./conffiles'})
                self.assertIn(b'Architecture: arm64',control.extractfile('./control').read())
            with tarfile.open(fileobj=io.BytesIO(parts[b'data.tar.gz'])) as content:
                self.assertEqual({i.name[2:]:(i.mode,content.extractfile(i).read())
                                  for i in content if i.isfile()},files)
        for path in ('../config','/etc/config','dir/../home','root\\file'):
            with self.assertRaises(ValueError):
                pkg.tar({path:(0o600,b'x')})

    def test_upgrade_never_adopts_unmanaged_files(self):
        for names in (['device'],['../gpu'],['wifi','wifi'],['all','wifi']):
            with self.assertRaises(ValueError):
                update.select(names,'kirin-upgrade')
        self.assertNotIn('device',update.select(['all'],'kirin-upgrade'))
        items = pkg.components()
        for old,count in [('1.0-1',0),('0.9-1',1)]:
            plan = update.assemble(items,['desktop'],{'kirin-l420-desktop':[old,'1.0-1']},True)
            self.assertEqual(len(plan),count)
        with self.assertRaises(ValueError):
            update.assemble(items,['desktop'],{'kirin-l420-desktop':[None,'1.0-1']},True)

    def test_future_standalone_component_needs_no_previous_package(self):
        name = 'kirin-l420-example'
        with patch.dict(pkg.VERSIONS,example='1.0-1'), patch.dict(pkg.NEEDS,example='libc6'):
            items = {'example':{'usr/share/kirin/example':(0o644,b'example')}}
            result = update.assemble(items,['example'],{name:[None,'1.0-1']},True)
            self.assertEqual(list(result),[name])
            self.assertIsNone(result[name][0]['old'])

    def test_release_has_no_simulation_or_user_settings(self):
        groups = pkg.components()
        with self.assertRaises(ValueError):
            pkg.release(groups)
        groups['device'] = {'vendor/test':(0o644,b'fixture')}
        files,plan = pkg.release(groups)
        self.assertEqual(set(files),{key+'.deb' for key in pkg.VERSIONS})
        self.assertNotIn('upgrade',plan)
        self.assertNotIn('etc/kirin/online.json',plan['assets'])
        for group,sha in plan['packages'].items():
            self.assertEqual(pkg.digest(files[group+'.deb'][1]),sha)

    def test_data_mounts_limited_to_two_enrolled_paths(self):
        row='1 0 8:5 /Shared /mnt/Shared rw,noexec,nosuid,nodev - ext4 /dev/sdd5 rw'
        home=row.replace('/Shared /mnt/Shared','/home/example /mnt/UOS-Home')
        self.assertTrue(shared_rows([row.split()]))
        self.assertTrue(shared_rows([home.split(),row.split()]))
        for bad in (home,row.replace('nodev','dev'),row.replace('/Shared ','/ '),
                    row.replace('ext4','vfat'),row.replace('sdd5','sdd4')):
            self.assertFalse(shared_rows([bad.split()]))
        self.assertFalse(shared_rows([row.split(),row.split()]))

    def test_vm_only_harness(self):
        for fast in (True,False):
            script = lab.body(fast)
            self.assertIn(b'linux,dummy-virt',script)
            self.assertIn(b'JAMMY-LAB-ONLY',script)
            self.assertEqual(b'/run/check.py verify' in script,not fast)
