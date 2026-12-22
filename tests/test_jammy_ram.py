import unittest
from hashlib import sha256
from unittest.mock import patch

from lab import jammy_l420 as sim, home_check
from trial import jammy_ram_build as preview
from scripts import jammy_ram_host as field, jammy_ram_plan as plan, trial_host


class JammyPreviewTests(unittest.TestCase):
    def parts(self):
        cfg = dict(home_check.SPEC, bytes=1234, sha256='a'*64)
        with patch.object(preview.native, 'core', return_value=(
                b'Preparing Ubuntu System\n    trap - EXIT\n    sleep 10\n    /bin/busybox reboot -f\n Returning to firmware.',{})):
            return preview.parts(cfg,b'')

    def test_no_old_images_or_writable_mounts(self):
        entry,files = self.parts()
        self.assertIn(b'Confirm before ENTER',entry)
        boot = files['usr/local/sbin/kirin-system'][1]
        for text in (b'ro,noload,nodev,nosuid,noexec', b'guard[\'check_layout\']', b'0x125d',
                     b"cmd('umount',str(holder))", b'LIBGL_ALWAYS_SOFTWARE=1',
                     b'WaylandEnable=false', b'/sbin/wpa_supplicant', b'AutomaticLogin=ubuntu'):
            self.assertIn(text,boot)
        self.assertLess(boot.index(b'    data = protect()'),boot.index(b'    load(data)'))
        self.assertLess(boot.index(b'    load(data)'),boot.index(b'    configure()'))
        all_data = b'\n'.join(d for _,d in files.values())
        for token in (b'.kirin-ubuntu-v1',b'home.img',b'system.img',b'mke2fs',b'mock-reconnected',
                      b'lab-check',b'LAB-FAILED',b'linux,dummy-virt',b'kirin_noble',b'ttyAMA0.service'):
            self.assertNotIn(token,all_data)
        self.assertIn(b'--make-rprivate',boot)
        self.assertIn(b'/opt/kirin-wifi',files['radio.py'][1])
        self.assertIn(b'nogateway',files['radio.py'][1])
        self.assertIn(b'AccelMethod" "none',files['payload/etc/X11/xorg.conf.d/20-l420.conf'][1])

    def test_no_automatic_reboot_or_lan(self):
        cmd = sim.command()
        flags = cmd[cmd.index('-append')+1].split()
        for flag in ('noresume','panic=0','kirin_jammy_ram','rdinit=/jammy-ram-init'):
            self.assertIn(flag,flags)
        self.assertNotIn('kirin_system',flags)
        self.assertNotIn('kirin_noble',flags)
        self.assertEqual(cmd[cmd.index('-nic')+1],'none')
        self.assertEqual(cmd.count('-drive'),1)
        self.assertIn('file=target.raw,if=none,format=raw,id=target',cmd)
        self.assertNotIn('-virtfs',cmd)
        self.assertIn('virtio-gpu-pci,xres=2160,yres=1440',cmd)

    def test_uos_reply(self):
        token = b'KIRIN-RAM-MEDIA-OK\n'
        self.assertTrue(field.verified_reply(token+b'Verification successful\n'))
        self.assertTrue(field.verified_reply(token))
        for data in (b'',token*2,b'Verification successful\n',token+b'failure'):
            self.assertFalse(field.verified_reply(data))

    def test_approved_append_only(self):
        old = (b"menuentry a {}\n"*4+b"menuentry 'Ubuntu 22.04 Service Check RAM' --id 'kirin-jammy' {\n"
               b"linux /kernel "+plan.previous.jammy.FLAGS.encode()+b"\ninitrd /kirin-jammy.gz\n}\n")
        with patch.object(plan,'BASELINE',sha256(old).hexdigest()):
            result = plan.menu(old)
            self.assertTrue(result.startswith(old))
            self.assertIn(b'initrd /kirin-ubuntu-net.gz /kirin-jammy-ram.gz',result)
            self.assertNotIn(b'kirin_watch',result[len(old):])
            with self.assertRaises(ValueError):
                plan.menu(result)
        program = trial_host.remote_program('jammy-ram')
        for part in ("data.count(b'menuentry ')==6","old=MENU.read_bytes()[:before['size']]",
                     'checked_stock(spec)','512*1024*1024','data.startswith(MENU.read_bytes())',
                     'len(new) < 9216','check_menu(tmp)'):
            self.assertIn(part,program)
        self.assertNotIn('reboot',program+field.MEDIA)
        compile(field.MEDIA,'preview-stage','exec')
        for part in ('os.link(tmp,str(dest))','digest(dest)==sha','directory(parent)',
                     'digest(Path(tmp))==sha','not os.path.lexists(str(dest))','/dev/sdd5'):
            self.assertIn(part,field.MEDIA)
