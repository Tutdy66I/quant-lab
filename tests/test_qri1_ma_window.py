"""Synthetic QRI-1 M2 preparation: pin current event semantics at a shared window."""
from fractions import Fraction
import unittest

from strategies.research import Config, run_backtest
from test_research import candles_from_prices


class MovingAverageWindowTests(unittest.TestCase):
    def test_existing_bullish_level_is_not_an_entry_event(self):
        candles = candles_from_prices(
            [100, 100, 120, 130, 140, 150], [100, 100, 100, 100, 125, 135]
        )
        # As of the last pre-window close, fast=125 and slow=350/3;
        # fast was already above slow one day before that (110 > 320/3).
        # A level rule entering at the first eligible open would finish at
        # 12000 (zero costs) or 6480 (10% fee + 20% slip each side).
        for fee, slip, level_final in ((0, 0, 12000), (0.1, 0.2, 6480)):
            with self.subTest(fee=fee, slippage=slip):
                result = run_backtest(candles, Config(2, 3), 4, 6, fee, slip)
                summary = result["summary"]
                self.assertEqual((summary["start"], summary["end"]),
                                 ("2024-01-05", "2024-01-06"))
                self.assertEqual(result["trades"], [])
                self.assertEqual(result["equity"], [10000, 10000])
                self.assertEqual(summary["initial"], 10000)
                self.assertEqual(summary["fees_paid"], 0)
                self.assertEqual(summary["final"], 10000)
                # The buy-and-hold benchmark has the same known fills as
                # this fixture's always-long level rule, under equal costs.
                self.assertEqual(summary["buy_hold_pct"], (level_final - 10000) / 100)

    def test_equal_warmup_means_then_cross_fills_at_next_open_and_settles(self):
        candles = candles_from_prices(
            [100, 100, 100, 100, 130, 140, 180, 500],
            [100, 100, 100, 100, 110, 160, 170, 500],
        )
        # Both averages equal 100 at index 3. Index 4 closes with
        # fast=115 > slow=110; index 5 opens at 160 (not signal close 130).
        # The index-7 sentinel is outside the exclusive end boundary.
        cases = (
            # fee, slip, buy price, sell price, buy fee, sell fee, mark, cash
            (0, 0, 160, 180, 0, 0, 8750, 11250),
            (0.1, 0.2, 192, 144, 1000, 675, Fraction(13125, 2), 6075),
        )
        for fee, slip, buy, sell, buy_fee, sell_fee, mark, final in cases:
            with self.subTest(fee=fee, slippage=slip):
                result = run_backtest(candles, Config(2, 3), 4, 7, fee, slip)
                self.assertEqual(len(result["trades"]), 1)
                trade, = result["trades"]
                self.assertEqual(
                    (trade["signal_date"], trade["entry_date"], trade["exit_date"]),
                    ("2024-01-05", "2024-01-06", "2024-01-07"),
                )
                self.assertEqual(trade["reason"], "period_end")
                self.assertIs(trade["forced"], True)
                for key, expected in (("entry_price", buy), ("exit_price", sell),
                                      ("buy_fee", buy_fee), ("sell_fee", sell_fee)):
                    self.assertAlmostEqual(trade[key], expected)
                self.assertAlmostEqual(trade["quantity"], (10000 - buy_fee) / buy)
                self.assertAlmostEqual(trade["pnl"], final - 10000)
                self.assertEqual(len(result["equity"]), 3)
                for actual, expected in zip(result["equity"], [10000, mark, final], strict=True):
                    self.assertAlmostEqual(actual, expected)
                self.assertEqual(result["summary"]["final"], final)
                self.assertEqual(result["summary"]["terminal_liquidations"], 1)
                self.assertEqual(result["summary"]["fees_paid"], buy_fee + sell_fee)
