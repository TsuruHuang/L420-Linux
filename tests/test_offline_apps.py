import unittest
from scripts import offline_apps as a
from trial.independent.offline_install import validate_apps


class OfflineTests(unittest.TestCase):
    def test_firefox_media_is_optional(self):
        libs = a.names(['firefox-media'])
        self.assertEqual(len(libs), 19)
        self.assertTrue({'libavcodec58', 'libavutil56', 'libswresample3'} <= set(libs))
        self.assertTrue(all(n.startswith(('lib', 'ocl-icd-lib')) for n in libs))
        self.assertEqual(a.names(['firefox']), ['firefox'])

    def test_groups(self):
        self.assertEqual(a.names(['curl']), ['curl', 'libcurl3-gnutls', 'libcurl4'])
        for names in ([], ['systemd'], ['wpasupplicant'], ['--allow-unauthenticated']):
            with self.assertRaises((RuntimeError, ValueError, SystemExit)):
                a.names(names)

    def test_signature_index_filter(self):
        p = dict(Package='firefox', Version='100.0~build1', Architecture='arm64',
                 Filename='pool/mozilla/browser.deb', SHA256='a'*64, Size='500')
        self.assertEqual(a.record(p, 'mozilla')['arch'], 'arm64')
        for q in (dict(Architecture='amd64'), dict(Filename='pool/../x.deb'), dict(SHA256='a')):
            with self.assertRaises((RuntimeError, ValueError, SystemExit)):
                a.record(dict(p, **q), 'mozilla')

    def test_exact_plan(self):
        ok = 'Inst curl [1] (2 local [arm64])\nConf curl (2 local [arm64])'
        app = {'curl': {'version': '2'}}
        validate_apps(ok, app)
        for bad in (ok+'\nRemv libc6', ok+'\nInst linux (2)', ok.replace('(2', '(3'), ok.splitlines()[0]):
            with self.assertRaises(SystemExit):
                validate_apps(bad, app)
