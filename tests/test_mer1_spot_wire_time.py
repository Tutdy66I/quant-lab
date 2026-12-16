import unittest

from research.mer1_spot_wire_time import parse_spot_wire_time


# Synthetic rows aligned at 2026-01-01 00:00:00 UTC, independent expected ends.
OPEN = 1_767_225_600_000
MIN_END = 1_767_225_660_000
HOUR_END = 1_767_229_200_000
BINANCE = [OPEN, "10", "12", "9", "11", "2", 1_767_225_659_999,
           "22", 3, "1", "11", "0"]
BYBIT = [str(OPEN), "10", "12", "9", "11", "2", "22"]
OKX = [str(OPEN), "10", "12", "9", "11", "2", "22", "22", "1"]


class SpotWireTimeTest(unittest.TestCase):
    def parse(self, venue, row, interval, clock, delay=250):
        return parse_spot_wire_time(
            venue, row, wire_interval=interval, observed_at_ms=clock,
            derived_delay_ms=delay,
        )

    def test_binance_uses_last_included_millisecond_and_delay(self):
        pending = self.parse("binance", BINANCE, "1m", MIN_END + 249)
        ready = self.parse("binance", BINANCE, "1m", MIN_END + 250)
        self.assertEqual((ready.window.open_ms, ready.window.end_ms), (OPEN, MIN_END))
        self.assertEqual(ready.closure_evidence, "derived_elapsed")
        self.assertFalse(pending.closed)
        self.assertTrue(ready.closed)
        malformed = BINANCE[:]
        malformed[6] = MIN_END
        with self.assertRaises(ValueError):
            self.parse("binance", malformed, "1m", MIN_END + 250)

    def test_bybit_hour_code_and_last_trade_are_not_confirmation(self):
        ready = self.parse("bybit", BYBIT, "60", HOUR_END + 250)
        self.assertEqual((ready.window.open_ms, ready.window.end_ms), (OPEN, HOUR_END))
        self.assertEqual(ready.closure_evidence, "derived_elapsed")
        self.assertTrue(ready.closed)
        self.assertFalse(self.parse("bybit", BYBIT, "60", HOUR_END + 249).closed)
        self.assertFalse(self.parse("bybit", BYBIT, "60", HOUR_END - 1).closed)
        with self.assertRaises(ValueError):
            self.parse("bybit", BYBIT, "1h", HOUR_END + 250)

    def test_okx_needs_both_confirmation_and_elapsed_window(self):
        ready = self.parse("okx", OKX, "1H", HOUR_END)
        self.assertEqual(ready.window.end_ms, HOUR_END)
        self.assertTrue(ready.closed)
        self.assertEqual(ready.closure_evidence, "source_confirmed")
        self.assertFalse(self.parse("okx", OKX, "1H", HOUR_END - 1).closed)
        unconfirmed = self.parse("okx", OKX[:-1] + ["0"], "1H", HOUR_END + 250)
        self.assertFalse(unconfirmed.closed)
        self.assertEqual(unconfirmed.closure_evidence, "source_unconfirmed")
        for bad in (OKX[:-1], OKX[:-1] + [1], OKX[:-1] + ["2"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.parse("okx", bad, "1H", HOUR_END + 250)

    def test_misaligned_timestamp_and_unsupported_daily_stay_out(self):
        for timestamp in (str(OPEN + 1), str(OPEN) + ".0", str(OPEN // 1000), OPEN):
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                self.parse("bybit", [timestamp] + BYBIT[1:], "1", MIN_END)
        with self.assertRaises(ValueError):
            self.parse("okx", OKX, "1Dutc", HOUR_END)
        with self.assertRaises(ValueError):
            self.parse("binance", BINANCE, "1m", MIN_END, delay=-1)
