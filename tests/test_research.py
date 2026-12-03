from dataclasses import replace
from fractions import Fraction
import json
import math
import pathlib
import subprocess
import sys
import tempfile
import unittest

from strategies.research import Candle, Config, experiment, load_snapshot, run_backtest


ROOT = pathlib.Path(__file__).resolve().parents[1]


def candles_from_prices(prices, opens=None):
    opens = prices if opens is None else opens
    return [
        Candle(1704067200 + index * 86400, opening, max(opening, close), min(opening, close), close)
        for index, (opening, close) in enumerate(zip(opens, prices, strict=True))
    ]


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.prices = [100, 100, 100, 120, 120, 80, 80, 80]
        self.opens = [100, 100, 100, 110, 150, 110, 90, 80]
        self.candles = candles_from_prices(self.prices, self.opens)

    def test_fill_is_next_open_and_includes_both_costs(self):
        result = run_backtest(self.candles, Config(2, 3), 4)
        trade, = result["trades"]
        self.assertEqual(trade["signal_date"], "2024-01-04")
        self.assertEqual(trade["entry_date"], "2024-01-05")
        self.assertEqual(trade["exit_date"], "2024-01-07")
        expected_final = 10000 * 0.999 / (150 * 1.0005) * (90 * 0.9995) * 0.999
        self.assertAlmostEqual(result["summary"]["final"], expected_final, places=5)
        self.assertAlmostEqual(trade["pnl"], expected_final - 10000)
        self.assertEqual(result["summary"]["completed_trades"], 1)
        self.assertEqual(result["summary"]["win_rate_pct"], 0)

    def test_costs_reconcile_two_trades_with_reinvestment_and_terminal_exit(self):
        candles = candles_from_prices(self.prices + [120, 120], self.opens + [100, 110])
        cases = (
            ("zero", Fraction(0), Fraction(0)),
            ("default", Fraction(1, 1000), Fraction(1, 2000)),
            ("double", Fraction(1, 500), Fraction(1, 1000)),
            ("fee only", Fraction(1, 10), Fraction(0)),
            ("slippage only", Fraction(0), Fraction(1, 5)),
            ("combined stress", Fraction(1, 10), Fraction(1, 5)),
        )
        for label, fee, slip in cases:
            with self.subTest(costs=label):
                result = run_backtest(candles, Config(2, 3), 4, fee=float(fee), slippage=float(slip))
                first, second = result["trades"]
                self.assertEqual(
                    [(t["entry_date"], t["exit_date"], t["reason"], t["forced"])
                     for t in (first, second)],
                    [("2024-01-05", "2024-01-07", "cross_down", False),
                     ("2024-01-10", "2024-01-10", "period_end", True)],
                )

                # Independent exact ledger from the fixed fill schedule. The
                # second order spends only the cash recovered from the first.
                capital = Fraction(10_000)
                exit_balances, fees = [], []
                first_units = None
                for trade, raw_buy, raw_sell in ((first, 150, 90), (second, 110, 120)):
                    paid, received = raw_buy * (1 + slip), raw_sell * (1 - slip)
                    entry_fee = capital * fee
                    units = (capital - entry_fee) / paid
                    gross_proceeds = units * received
                    exit_fee = gross_proceeds * fee
                    ending_cash = gross_proceeds - exit_fee
                    for field, expected in (
                        ("capital", capital), ("entry_price", paid), ("exit_price", received),
                        ("quantity", units), ("buy_fee", entry_fee), ("sell_fee", exit_fee),
                        ("pnl", ending_cash - capital),
                    ):
                        self.assertAlmostEqual(trade[field], float(expected), places=8, msg=field)
                    if first_units is None:
                        first_units = units
                    exit_balances.append(ending_cash)
                    fees.extend((entry_fee, exit_fee))
                    capital = ending_cash

                first_cash, final_cash = exit_balances
                expected_equity = [first_units * 120, first_units * 80] + [first_cash] * 3 + [final_cash]
                self.assertEqual(len(result["equity"]), len(expected_equity))
                for actual, expected in zip(result["equity"], expected_equity, strict=True):
                    self.assertAlmostEqual(actual, float(expected), places=8)
                summary = result["summary"]
                self.assertEqual(summary["completed_trades"], 1)
                self.assertEqual(summary["terminal_liquidations"], 1)
                self.assertEqual(summary["final"], round(float(final_cash), 6))
                self.assertEqual(summary["fees_paid"], round(float(sum(fees)), 6))
                self.assertEqual(summary["return_pct"], round(float((final_cash / 10_000 - 1) * 100), 4))
                # The benchmark buys once at 150 and exits once at 120.
                hold_return = ((Fraction(120, 150) * (1 - fee) ** 2 * (1 - slip) / (1 + slip)) - 1) * 100
                self.assertEqual(summary["buy_hold_pct"], round(float(hold_return), 4))

    def test_flat_strategy_pays_no_costs_but_buy_hold_benchmark_still_does(self):
        candles = candles_from_prices([100] * 7, [100] * 4 + [125, 100, 100])
        for fee, slip, benchmark in ((0, 0, -20.0), (0.10, 0.20, -56.8)):
            with self.subTest(fee=fee, slippage=slip):
                result = run_backtest(candles, Config(2, 3), 4, fee=fee, slippage=slip)
                self.assertEqual(result["trades"], [])
                self.assertEqual(result["equity"], [10_000] * 3)
                self.assertEqual(result["summary"]["final"], 10_000)
                self.assertEqual(result["summary"]["fees_paid"], 0)
                self.assertEqual(result["summary"]["return_pct"], 0)
                self.assertEqual(result["summary"]["buy_hold_pct"], benchmark)

    def test_current_and_future_closes_cannot_change_entry_at_todays_open(self):
        altered = self.prices[:4] + [1, 1000, 1, 1000]
        a = run_backtest(self.candles, Config(2, 3), 4)["trades"][0]
        b = run_backtest(candles_from_prices(altered, self.opens), Config(2, 3), 4)["trades"][0]
        for field in ("signal_date", "entry_date", "entry_price", "quantity"):
            self.assertEqual(a[field], b[field], field)

    def test_close_loss_waits_for_following_open_and_allows_gap_loss(self):
        opens = self.opens[:]
        opens[5] = 60
        result = run_backtest(candles_from_prices(self.prices, opens), Config(2, 3, close_loss=0.10), 4)
        trade, = result["trades"]
        self.assertEqual(trade["reason"], "close_loss")
        self.assertEqual(trade["exit_date"], "2024-01-06")
        self.assertLess(trade["return_pct"], -50)

    def test_volatility_filter_skips_entry_without_delayed_purchase(self):
        result = run_backtest(self.candles, Config(2, 3, max_daily_vol=0.01, vol_window=2), 4)
        self.assertEqual(result["summary"]["blocked_entries"], 1)
        self.assertEqual(result["trades"], [])
        self.assertEqual(result["summary"]["final"], 10000)

    def test_terminal_liquidation_is_costed_but_excluded_from_win_rate(self):
        result = run_backtest(self.candles, Config(2, 3), 4, 5, fee=0.01, slippage=0.02)
        expected = 10000 * 0.99 / (150 * 1.02) * (120 * 0.98) * 0.99
        self.assertAlmostEqual(result["summary"]["final"], expected, places=5)
        self.assertAlmostEqual(result["summary"]["max_dd_pct"], (1 - expected / 10000) * 100, places=3)
        self.assertIsNone(result["summary"]["win_rate_pct"])
        self.assertEqual(result["summary"]["completed_trades"], 0)
        self.assertEqual(result["summary"]["terminal_liquidations"], 1)
        self.assertTrue(result["trades"][0]["forced"])

    def test_holdout_starts_flat_without_inheriting_training_position(self):
        result = run_backtest(self.candles, Config(2, 3), 5)
        self.assertEqual(result["trades"], [])
        self.assertEqual(result["summary"]["final"], 10000)

    def test_holdout_prices_do_not_affect_training_or_selection(self):
        prices = [100, 100, 100, 120, 120, 80, 80, 80] * 10
        original = candles_from_prices(prices)
        configs = [Config(2, 3), Config(2, 4)]
        a, _ = experiment(original, configs)
        start = max(config.warmup for config in configs)
        split = start + int((len(original) - start) * 0.7)
        changed = prices[:split] + [prices[i] * (1 + (i - split) * 0.2) for i in range(split, len(prices))]
        b, _ = experiment(candles_from_prices(changed), configs)
        self.assertEqual(a["selected_on_train"], b["selected_on_train"])
        self.assertEqual([row["train"] for row in a["candidates"]], [row["train"] for row in b["candidates"]])
        self.assertNotEqual([row["holdout"] for row in a["candidates"]], [row["holdout"] for row in b["candidates"]])

    def test_invalid_close_fails_at_signal_warmup_and_final_valuation(self):
        config = Config(2, 3)
        for index in (0, 7):
            for invalid in (math.nan, math.inf, -math.inf, 0, -1):
                with self.subTest(index=index, invalid=invalid):
                    candles = self.candles[:]
                    candles[index] = replace(candles[index], close=invalid)
                    with self.assertRaisesRegex(
                        ValueError, rf"candle close at index {index} must be finite and positive"
                    ):
                        run_backtest(candles, config, 4)

    def test_invalid_close_fails_at_volatility_warmup_boundary(self):
        config = Config(2, 3, max_daily_vol=0.5, vol_window=5)
        candles = candles_from_prices([100, 100, 100, 100, 100, 120, 120, 80])
        self.assertEqual(len(run_backtest(candles, config, 6)["trades"]), 1)
        candles[0] = replace(candles[0], close=math.nan)
        with self.assertRaisesRegex(ValueError, "candle close at index 0 must be finite and positive"):
            run_backtest(candles, config, 6)

    def test_invalid_open_fails_even_without_a_trade(self):
        baseline = candles_from_prices([100] * 8)
        self.assertEqual(run_backtest(baseline, Config(2, 3), 4)["trades"], [])
        for index in (4, 5):
            for invalid in (math.nan, math.inf, -math.inf, 0, -1):
                with self.subTest(index=index, invalid=invalid):
                    candles = baseline[:]
                    candles[index] = replace(candles[index], open=invalid)
                    with self.assertRaisesRegex(
                        ValueError, rf"candle open at index {index} must be finite and positive"
                    ):
                        run_backtest(candles, Config(2, 3), 4)

    def test_invalid_unused_prices_outside_window_do_not_change_results(self):
        config = Config(2, 3)
        candles = candles_from_prices([100, *self.prices, 100], [100, *self.opens, 100])
        baseline = run_backtest(candles, config, 5, 9)
        self.assertEqual(len(baseline["trades"]), 1)
        candles[0] = replace(candles[0], open=math.nan, close=math.inf)
        candles[1] = replace(candles[1], open=0)
        candles[9] = replace(candles[9], open=-1, close=math.nan)
        self.assertEqual(run_backtest(candles, config, 5, 9), baseline)

    def test_snapshot_removes_unconfirmed_tail_and_rejects_bad_prices_or_gaps(self):
        raw = [[c.timestamp, c.open, c.high, c.low, c.close, 0, 1, 1] for c in self.candles]
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "snapshot.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual(len(load_snapshot(path)), len(raw) - 1)
            for value in (0, -1, math.nan):
                broken = [row[:] for row in raw]
                broken[2][4] = value
                path.write_text(json.dumps(broken), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_snapshot(path)
            path.write_text(json.dumps(raw[:2] + raw[3:]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contiguous"):
                load_snapshot(path)

    def test_saved_experiment_is_reproducible_from_another_working_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(
                [sys.executable, str(ROOT / "strategies/research.py"), "--output-root", temp],
                cwd=temp, check=True, stdout=subprocess.DEVNULL,
            )
            for relative in ("data/param_sweep.json", "data/research_trades.csv", "docs/策略迭代报告.md"):
                self.assertEqual(
                    (pathlib.Path(temp) / relative).read_text(encoding="utf-8"),
                    (ROOT / relative).read_text(encoding="utf-8"), relative,
                )


if __name__ == "__main__":
    unittest.main()
