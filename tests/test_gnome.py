import io
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from scripts import gnome_host as controller, trial_host as host
from trial import gnome_build as build

item = controller.describe


def example():
    return (b'# unchanged\n'+b"menuentry 'old' { old }\n"*5 +
            b"menuentry 'Ubuntu 24.04 Desktop RAM' 'kirin-desktop' {\n linux /v " +
            b'x'*1100+b' '+build.desk.FLAGS.encode() +
            b'\n initrd /kirin-ubuntu-net.gz /kirin-panel.gz /kirin-panel-kms.gz /kirin-desktop.gz\n}\n')


class Gnome(unittest.TestCase):
    def test_present_intervals(self):
        from probes.gnome_present import summary
        rows = [(40, 1000, 1.0), (41, 17667, 1.017), (43, 51000, 1.05)]
        self.assertEqual(summary(rows), dict(intervals=2, missed_counters=1,
                                           min_ms=16.667, max_ms=33.333,
                                           median_ms=25.0, wall_ms=50.0))
        for invalid in [[], rows[:1], rows[::-1], rows[:1] * 2]:
            with self.assertRaises(ValueError):
                summary(invalid)

    def test_gnome_tools(self):
        from trial import gnome_tools as tools
        ns = {'__name__':'test'}
        exec(compile(tools.panel(), 'panel', 'exec'), ns)
        self.assertIn(b'Option "XkbRules" "evdev"', tools.panel())
        self.assertIn(b'Option "AutoAddDevices" "false"', tools.panel())
        self.assertIn(b'SendCoreEvents', tools.panel())
        self.assertEqual(ns['input_roles']('ID_INPUT=1\nID_INPUT_MOUSE=1'), ['MOUSE'])
        self.assertEqual(ns['input_roles']('ID_INPUT=1\nID_INPUT_MOUSE=1\nID_INPUT_TOUCHPAD=1'), ['TOUCHPAD'])
        self.assertEqual(ns['input_roles']('ID_INPUT=1\nID_INPUT_MOUSE=1\nID_INPUT_TOUCHSCREEN=1'), [])
        self.assertEqual(ns['input_roles']('ID_INPUT_MOUSE=1'), [])
        for code in [tools.session(), tools.controls()]:
            compile(code, 'window', 'exec')
        self.assertIn(b"'WM_DELETE_WINDOW', root.destroy", tools.controls())
        self.assertNotIn(b'lab.py', tools.entry())
        self.assertIn(b'xrandr --current', tools.terminal())

    def test_tools_menu(self):
        ns = {'__name__':'test'}
        source = host.remote_program('gnome-tools')
        self.assertLess(len(shlex.quote(source)),7600)
        exec(compile(source,'tools','exec'),ns)
        with tempfile.TemporaryDirectory(dir=host.BASE) as tmp:
            folder = Path(tmp)
            old = controller.compact(example())
            new = old.replace(b' /kirin-gnome.gz\n',b' /kirin-gnome.gz /kirin-gnome-tools.gz\n')
            image = b't'*32000
            spec = dict(gnome_menu=item(old), menu=item(new), image=item(image))
            for key, name in [('network','ubuntu-net'),('panel','panel'),('kms','panel-kms'),
                              ('desktop','desktop'),('gnome','gnome')]:
                (folder/('kirin-'+name+'.gz')).write_bytes(name.encode())
                spec[key+'_image'] = item(name.encode())
            ns.update(IMAGE=folder/'ram', LAN=folder/'lan', NETWORK=folder/'kirin-ubuntu-net.gz',
                      MENU=folder/'menu', checked_stock=lambda s:None, check_menu=lambda p:None,
                      sync_directory=lambda p:None, Path=lambda n:folder/Path(n).name)
            ns['MENU'].write_bytes(old)
            with patch.object(ns['os'], 'statvfs', create=True) as fs:
                fs.return_value.f_frsize = 4096
                fs.return_value.f_bavail = 400000
                with self.assertRaises(ValueError):
                    ns['apply']('install', spec, io.BytesIO(image+old))
                self.assertEqual(ns['MENU'].read_bytes(),old)
                ns['apply']('install', spec, io.BytesIO(image+new))
                ns['apply']('verify', spec, None)
                self.assertEqual(ns['MENU'].read_bytes(),new)
                self.assertEqual(source, host.remote_program('gnome-debug'))
                updated = new.replace(b' /kirin-gnome-tools.gz\n',
                                      b' /kirin-gnome-tools.gz /kirin-gnome-debug.gz\n')
                debug = b'd'*90000
                debug_spec = dict(spec, tools_image=item(image), tools_menu=item(new),
                                  menu=item(updated), image=item(debug))
                ns['apply']('install', debug_spec, io.BytesIO(debug+updated))
                self.assertEqual(ns['MENU'].read_bytes(),updated)
                ns['apply']('verify', debug_spec, None)
                ns['apply']('remove', debug_spec, None)
                self.assertEqual(ns['MENU'].read_bytes(),new)
                self.assertFalse((folder/'kirin-gnome-debug.gz').exists())
                ns['apply']('remove', spec, None)
                self.assertEqual(ns['MENU'].read_bytes(),old)
                self.assertFalse((folder/'kirin-gnome-tools.gz').exists())

    def test_debug_scope_and_report(self):
        from scripts.gnome_client import validate
        from trial import gnome_debug as debug
        from scripts import boot_archive
        with patch.object(debug, 'glxinfo', return_value=b'test'):
            files = boot_archive.members(debug.addon())[1]
        self.assertNotIn('debug.pub', files)
        for name, (_, data) in files.items():
            if name.endswith('.py'):
                compile(data, name, 'exec')
            self.assertNotIn(b'lab-client', data)
            self.assertNotIn(b'BEGIN OPENSSH PRIVATE KEY', data)
        config = files['gnome-sshd.conf'][1]
        self.assertIn(b'AuthenticationMethods publickey', config)
        self.assertIn(b'PasswordAuthentication no', config)
        self.assertIn(b'PermitRootLogin no', config)
        self.assertIn(b'DisableForwarding yes', config)
        self.assertIn(b'Subsystem sftp internal-sftp', config)
        self.assertNotIn(b'ForceCommand', config)
        self.assertIn(b'gui() { exit 42;',files['gui.rc'][1])
        report = dict(cores=8, mode=['2160x1440','60.00'], glx='llvmpipe',
                      shell_libs=['libmutter'],cpu_pct=[{'gnome-shell':100}]*6)
        self.assertEqual(validate(report), report)
        for diff in [dict(extra='unexpected'), dict(cpu_pct=[]), dict(glx='bad')]:
            with self.assertRaises(ValueError):
                validate(dict(report, **diff))

    def test_flags_and_radio(self):
        old = example()
        new = controller.compact(old)
        self.assertIn(build.FLAGS.encode(), new)
        self.assertTrue(new.startswith(b'# unchanged\n'+old[old.rindex(b'menuentry '):]))
        for bad in (b'kirin_home', b'kirin_system', b'kirin_remote', b'resume=bad'):
            with self.assertRaises(ValueError):
                controller.compact(old.replace(b'/v ', b'/v '+bad+b' '))
        for code in (build.runtime(), build.controls(), (build.HERE/'gnome_session.py').read_bytes()):
            compile(code, 'gnome', 'exec')
        self.assertIn(b"'+extension'", build.runtime())
        self.assertIn(b'/opt/kirin-wifi/wpa_supplicant', build.runtime())
        self.assertFalse({'wpasupplicant', 'network-manager'} & set(build.stage.PACKAGES))
        self.assertIn(b'--exclude=usr/sbin', build.entry())
        self.assertIn(b'--exclude=etc/kirin/authorized_keys', build.entry())
        self.assertNotIn(b'lab.py', build.entry())
        self.assertNotIn(b'kirin_desktop', build.entry())
        self.assertNotIn(b'kirin_desktop', build.runtime())

    def test_publish_retire_restore(self):
        ns = {'__name__':'test'}
        code = host.remote_program('gnome')
        self.assertLess(len(shlex.quote(code)), 7600)
        exec(compile(code, 'gnome', 'exec'), ns)
        with tempfile.TemporaryDirectory(dir=host.BASE) as tmp:
            folder = Path(tmp)

            def put(name, raw):
                ns[name] = folder/name
                ns[name].write_bytes(raw)
                return item(raw)

            old = example()
            new = controller.compact(old)
            image = b'g'*60000001
            ram, lan = put('IMAGE', b'ram'), put('LAN', b'lan')
            home, system = put('kirin-home.gz', b'home'), put('kirin-system.gz', b'system')
            spec = dict(offline=dict(image=ram), previous_lan=lan['sha256'],
                        network_image=put('NETWORK', b'net'), home_image=home, linked_image=system,
                        panel_image=put('kirin-panel.gz', b'panel'), kms_image=put('kirin-panel-kms.gz', b'kms'),
                        desktop_image=put('kirin-desktop.gz', b'desk'), desktop_menu=put('MENU', old),
                        retired={'ubuntu-ram':ram,'ubuntu-lan':lan,'home':home,'system':system},
                        menu=item(new), image=item(image))
            ns.update(checked_stock=lambda s: None, check_menu=lambda f: None,
                      sync_directory=lambda p: None, Path=lambda n: folder/Path(n).name)
            apply = ns['apply']
            extra = folder/'kirin-gnome.gz'
            saved = {p:p.read_bytes() for p in folder.iterdir()}
            with patch.object(ns['os'], 'statvfs', create=True) as fs:
                fs.return_value.f_frsize = 4096
                fs.return_value.f_bavail = 400000
                with self.assertRaises(ValueError):
                    apply('install', spec, io.BytesIO(image+new[:-1]))
                self.assertFalse(extra.exists())
                self.assertEqual(ns['MENU'].read_bytes(), old)
                ns['IMAGE'].write_bytes(b'wrong')
                with self.assertRaises(ValueError):
                    apply('install', spec, io.BytesIO())
                ns['IMAGE'].write_bytes(b'ram')
                apply('install', spec, io.BytesIO(image+new))
                self.assertFalse(ns['IMAGE'].exists())
                self.assertEqual(ns['MENU'].read_bytes(), new)
                apply('verify', spec, None)
                with self.assertRaises(ValueError):
                    apply('remove', spec, io.BytesIO(b'ramlanwrong'))
                self.assertEqual(ns['MENU'].read_bytes(), new)
                self.assertTrue(extra.exists())
                apply('remove', spec, io.BytesIO(b'ramlanhomesystem'+old))
                self.assertEqual(saved, {p:p.read_bytes() for p in folder.iterdir()})
