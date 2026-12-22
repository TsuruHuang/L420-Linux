import unittest
from scripts import jammy_apps
from trial import partition_apps as apps


class AppPlanTests(unittest.TestCase):
    def test_only_exact_install(self):
        self.assertEqual(set(jammy_apps.PACKAGES),apps.EXPECTED)
        ok='\n'.join(f'Inst {name} (1 local [arm64])\nConf {name}' for name in apps.EXPECTED)
        apps.validate(ok,False)
        for bad in ('',ok+'\nRemv systemd',ok+'\nInst extra',ok.replace('Conf sqlite3',''),
                    ok.replace('Inst drawing','Inst drawing [1]')):
            with self.assertRaises(SystemExit):
                apps.validate(bad,False)

    def test_only_remove_demo(self):
        apps.validate('Remv gtk-3-examples [1]',True)
        for bad in ('Remv drawing','Remv gtk-3-examples\nRemv libc6','Purg gtk-3-examples',''):
            with self.assertRaises(SystemExit):
                apps.validate(bad,True)
