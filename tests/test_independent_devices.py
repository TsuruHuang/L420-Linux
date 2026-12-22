from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import subprocess
import unittest
from trial.independent import amp


ROOT = Path(amp.__file__).resolve().parent


class DeviceTests(unittest.TestCase):
    def test_no_boot_wait_or_retry(self):
        for path in ROOT.glob('*.service'):
            body = path.read_text()
            self.assertIn('ConditionKernelCommandLine=kirin_partition', body)
            self.assertIn('Restart=no', body)
            self.assertIn('TimeoutStopSec=5s', body)
            self.assertNotIn('WantedBy=', body)
        attach = (ROOT / 'kirin-bluetooth.service').read_text()
        self.assertIn('ConditionPathExists=!/sys/class/bluetooth/hci0', attach)
        self.assertIn('hciattach-hisi -n /dev/hwbt hisi', attach)
        self.assertIn('OnBootSec=50s', (ROOT / 'kirin-bluetooth.timer').read_text())

    def test_audio_limits(self):
        body = (ROOT / 'default.pa').read_text()
        self.assertTrue(body.startswith('.include /etc/pulse/default.pa\n.nofail'))
        self.assertIn('profile=output:analog-stereo', body)
        self.assertIn('rate=48000 fragments=2 fragment_size=3840 tsched=0', body)
        self.assertIn('auto_switch=0', body)
        self.assertIn(amp.SINK, body)

    def test_fail_closed_on_missing_pulse(self):
        with patch.object(amp, 'validate'), patch.object(amp, 'pulse', return_value='auto_null'), \
                patch.object(amp.time, 'sleep'), patch.object(subprocess, 'run') as run:
            with self.assertRaises(RuntimeError):
                amp.main()
            run.assert_not_called()

    def test_late_card_load_is_bounded_and_matches_profile(self):
        self.assertIn('load-module '+' '.join(amp.CARD), (ROOT/'default.pa').read_text())
        fake='0\tauto_null\tmodule-null-sink.c\n'
        calls=[]
        def pulse(*args):
            calls.append(args)
            if args[-1]=='sinks':
                return amp.SINK if calls.count(('load-module',*amp.CARD))==2 else fake
            if args[0]=='load-module' and calls.count(args)==1:
                raise subprocess.CalledProcessError(1,'pactl')
            return ''
        with patch.object(amp,'pulse',side_effect=pulse),patch.object(amp.time,'sleep'):
            amp.wait_for_speaker()
        self.assertEqual(calls.count(('load-module',*amp.CARD)),2)
        self.assertEqual(calls[-1],('set-sink-volume',amp.SINK,'16384'))

    def test_leave_active_audio_alone(self):
        for sink,module,stream in [('bluez_sink','', ''),('auto_null','module-alsa-card',''),
                                    ('auto_null','','playing')]:
            replies={'sinks':'0 '+sink+' module-null-sink.c','modules':module,'sink-inputs':stream}
            with patch.object(amp,'pulse',side_effect=lambda *a:replies[a[-1]]) as pulse,\
                    patch.object(amp.time,'sleep'), self.assertRaises(RuntimeError):
                amp.wait_for_speaker()
            self.assertTrue(all(c.args[0]=='list' for c in pulse.call_args_list))

    def test_start_and_cap_only_initial_loud_volume(self):
        for volume in ('30%', '98%'):
            with TemporaryDirectory() as tmp, patch.object(amp, 'validate'), \
                    patch.object(amp, 'properties', return_value=['User=ubuntu']), \
                    patch.object(amp.time, 'sleep'), patch.object(amp.tempfile, 'TemporaryDirectory') as folder, \
                    patch.object(amp, 'pulse', side_effect=[amp.SINK, volume, '']) as pulse, \
                    patch.object(subprocess, 'run') as run, patch.object(amp.stat, 'S_IMODE', return_value=0o700):
                folder.return_value.__enter__.return_value = tmp
                amp.main()
                self.assertEqual(run.call_count, 2)
                self.assertIn('User=ubuntu', run.call_args_list[0].args[0])
                self.assertEqual(pulse.call_count, 2 if volume == '30%' else 3)
