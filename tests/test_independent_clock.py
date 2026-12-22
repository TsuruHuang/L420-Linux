import unittest
from unittest.mock import patch
from trial.independent import clock_sync as clock


class ClockTests(unittest.TestCase):
    def test_local_clock(self):
        self.assertEqual(clock.correction(99, 101, 28900), -28800)
        self.assertEqual(clock.correction(99, 101, 100), 0)
        self.assertIsNone(clock.correction(100, 120, 28900))
        self.assertIsNone(clock.correction(99, 101, 1100))
        self.assertIsNone(clock.correction(28800, 28800, 0))

    def test_single_authenticated_date(self):
        with patch.object(clock.os, 'geteuid', return_value=0, create=True), \
                patch.object(clock.subprocess, 'check_output') as get:
            get.return_value = b'HTTP/2 200\r\nDate: Thu, 01 Jan 1970 00:00:01 GMT\r\n'
            with patch.object(clock.time, 'monotonic', return_value=1):
                self.assertEqual(clock.sample(clock.SITES[0]), .5)
                self.assertEqual(get.call_args.kwargs['user'], 65534)
            get.return_value *= 2
            with self.assertRaises(ValueError):
                clock.sample(clock.SITES[0])
