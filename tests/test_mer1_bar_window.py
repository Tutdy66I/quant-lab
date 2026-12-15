"""Hand-calculated synthetic UTC rollover and closure regressions."""
import unittest

from research.mer1_bar_window import BarWindow


class Mer1BarWindowTests(unittest.TestCase):
    # 2024-01-01 00:00:00 UTC = 1704067200000, neighboring bars hand-calculated.
    def test_minute_ending_at_utc_midnight_is_half_open(self):
        prior = BarWindow.from_inclusive_close(1704067140000, "1m", 1704067199999)
        following = BarWindow(1704067200000, "1m")
        self.assertEqual(prior.end_ms, 1704067200000)
        self.assertEqual(following.end_ms, 1704067260000)
        self.assertFalse(prior.is_closed(1704067199999))
        self.assertTrue(prior.is_closed(1704067200000))
        self.assertFalse(following.is_closed(1704067200000))

    def test_hour_waits_for_time_and_does_not_override_source_unclosed(self):
        window = BarWindow(1704063600000, "1h")  # 2023-12-31 23:00 UTC
        self.assertEqual(window.end_ms, 1704067200000)
        self.assertFalse(window.is_closed(1704067199999, source_confirmed=True))
        self.assertFalse(window.is_closed(1704067200001, source_confirmed=False))
        self.assertTrue(window.is_closed(1704067200000, source_confirmed=True))

    def test_rejects_bad_alignment_interval_and_inclusive_close(self):
        for start, interval in ((1704067200001, "1m"), (1704067140000, "1h"),
                                (1704067200000, "1d"), (1704067200000, [])):
            with self.subTest(start=start, interval=interval), self.assertRaises(ValueError):
                BarWindow(start, interval)
        for close in (1704067199998, 1704067200000):
            with self.subTest(close=close), self.assertRaises(ValueError):
                BarWindow.from_inclusive_close(1704067140000, "1m", close)

    def test_rejects_coercion_of_times_and_closure_markers(self):
        for bad in (-1, True, 1704067200000.0, "1704067200000"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    BarWindow(bad, "1m")
                with self.assertRaises(ValueError):
                    BarWindow(0, "1m").is_closed(bad)
                with self.assertRaises(ValueError):
                    BarWindow.from_inclusive_close(0, "1m", bad)
        for marker in (0, 1, "0", "1"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                BarWindow(0, "1m").is_closed(60000, source_confirmed=marker)
