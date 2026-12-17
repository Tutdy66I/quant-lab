from dataclasses import replace
from unittest import TestCase

from research.mer1_spot_provenance import SpotCandleOrigin, parse_spot_receipt_time


OPEN = 1_767_225_600_000
END = 1_767_225_660_000
BYBIT = SpotCandleOrigin("bybit", "/v5/market/kline", "spot", "trade", "BTCUSDT", "1")
ROW = [str(OPEN), "10", "12", "9", "11", "2", "22"]


class SpotCandleProvenanceTest(TestCase):
    def parse(self, expected, received, row=ROW):
        return parse_spot_receipt_time(
            row, expected=expected, received=received, observed_at_ms=END + 250,
            derived_delay_ms=250,
        )

    def test_three_exact_receipts_map_to_same_independent_utc_window(self):
        cases = [
            (SpotCandleOrigin("binance", "/api/v3/klines", "spot", "trade",
                              "BTCUSDT", "1m"),
             [OPEN, "10", "12", "9", "11", "2", END - 1, "22", 3, "1", "11", "0"],
             "derived_elapsed"),
            (BYBIT, ROW, "derived_elapsed"),
            (SpotCandleOrigin("okx", "/api/v5/market/candles", "spot", "trade",
                              "BTC-USDT", "1m"), ROW + ["22", "1"], "source_confirmed"),
        ]
        for origin, row, evidence in cases:
            with self.subTest(venue=origin.venue):
                parsed = self.parse(origin, replace(origin), row)
                self.assertEqual((parsed.window.open_ms, parsed.window.end_ms), (OPEN, END))
                self.assertTrue(parsed.closed)
                self.assertEqual(parsed.closure_evidence, evidence)

    def test_valid_shape_cannot_override_conflicting_receipt_metadata(self):
        mismatches = dict(venue="okx", path="/v5/market/index-price-kline",
                          market="linear", price_type="mark", instrument="ETHUSDT",
                          wire_interval="60")
        for field, value in mismatches.items():
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                self.parse(BYBIT, replace(BYBIT, **{field: value}))

    def test_two_matching_claims_cannot_make_an_unsupported_feed_valid(self):
        for changes, message in [
            ({"path": "/v5/market/mark-price-kline"}, "endpoint"),
            ({"market": "linear"}, "spot trade candles"),
            ({"price_type": "index"}, "spot trade candles"),
            ({"venue": "unknown"}, "endpoint"),
            ({"wire_interval": "D"}, "interval"),
        ]:
            origin = replace(BYBIT, **changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                self.parse(origin, replace(origin))

    def test_absent_metadata_is_not_inferred_from_a_valid_row(self):
        with self.assertRaisesRegex(ValueError, "origin metadata"):
            self.parse(BYBIT, None)
        for value in ("", " BTCUSDT", None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "instrument"):
                replace(BYBIT, instrument=value)
