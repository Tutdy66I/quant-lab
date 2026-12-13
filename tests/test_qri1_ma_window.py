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

    def test_equal_means_then_cross_down_sells_only_at_next_eligible_open(self):
        # With MA(2,3), index 3 crosses up (110 > 320/3), index 5
        # is equal (120), then index 6 crosses down (105 < 110).
        # The index-7 sell open is 80, not the signal close 90 or
        # the fill-day close 200. The index-8 candle is out of window.
        closes = [100, 100, 100, 120, 120, 120, 90, 200, 500]
        opens = [100, 100, 100, 100, 100, 110, 95, 80, 500]
        cases = (
            # fee, slip, shares, buy fee, sell fee, marked equity, exit cash, hold %
            (0, 0, 100, 0, 0, (12000, 12000, 9000), 8000, 100),
            (0.1, 0.2, 75, 1000, 480, (9000, 9000, 6750), 4320, 8),
        )
        for fee, slip, shares, buy_fee, sell_fee, marks, cash, hold_pct in cases:
            for scale in (1, 4):
                with self.subTest(fee=fee, slippage=slip, price_scale=scale):
                    candles = candles_from_prices(
                        [p * scale for p in closes], [p * scale for p in opens]
                    )
                    result = run_backtest(candles, Config(2, 3), 4, 8, fee, slip)
                    self.assertEqual(
                        result, run_backtest(candles[:8], Config(2, 3), 4, 8, fee, slip)
                    )
                    trade, = result["trades"]
                    self.assertEqual(
                        (trade["signal_date"], trade["entry_date"], trade["exit_date"]),
                        ("2024-01-04", "2024-01-05", "2024-01-08"),
                    )
                    self.assertEqual(trade["reason"], "cross_down")
                    self.assertIs(trade["forced"], False)
                    self.assertAlmostEqual(trade["quantity"], shares / scale)
                    self.assertAlmostEqual(trade["exit_price"], scale * (80 if not fee else 64))
                    self.assertAlmostEqual(trade["buy_fee"], buy_fee)
                    self.assertAlmostEqual(trade["sell_fee"], sell_fee)
                    self.assertAlmostEqual(trade["pnl"], cash - 10000)
                    self.assertEqual(len(result["equity"]), 4)
                    for actual, expected in zip(result["equity"], (*marks, cash), strict=True):
                        self.assertAlmostEqual(actual, expected)
                    summary = result["summary"]
                    self.assertEqual((summary["start"], summary["end"], summary["days"]),
                                     ("2024-01-05", "2024-01-08", 4))
                    self.assertEqual(summary["completed_trades"], 1)
                    self.assertEqual(summary["terminal_liquidations"], 0)
                    self.assertEqual(summary["fees_paid"], buy_fee + sell_fee)
                    self.assertEqual(summary["final"], cash)
                    self.assertEqual(summary["buy_hold_pct"], hold_pct)

    def test_end_excludes_sell_open_and_uses_last_eligible_close(self):
        closes = [100, 100, 100, 120, 120, 120, 90, 200]
        opens = [100, 100, 100, 100, 100, 110, 95, 80]
        # Cut the same window one day earlier: the sell signal can only
        # execute at the excluded open. Settlement instead uses 90.
        for fee, slip, exit_price, sell_fee, cash in (
            (0, 0, 90, 0, 9000),
            (0.1, 0.2, 72, 540, 4860),
        ):
            with self.subTest(fee=fee, slippage=slip):
                candles = candles_from_prices(closes, opens)
                result = run_backtest(candles, Config(2, 3), 4, 7, fee, slip)
                self.assertEqual(
                    result, run_backtest(candles[:7], Config(2, 3), 4, 7, fee, slip)
                )
                trade, = result["trades"]
                self.assertEqual((trade["exit_date"], trade["reason"]),
                                 ("2024-01-07", "period_end"))
                self.assertIs(trade["forced"], True)
                self.assertAlmostEqual(trade["exit_price"], exit_price)
                self.assertAlmostEqual(trade["sell_fee"], sell_fee)
                self.assertAlmostEqual(result["equity"][-1], cash)
                summary = result["summary"]
                self.assertEqual(summary["days"], 3)
                self.assertEqual(summary["completed_trades"], 0)
                self.assertEqual(summary["terminal_liquidations"], 1)
                self.assertEqual(summary["final"], cash)
