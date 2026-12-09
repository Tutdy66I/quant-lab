"""Long-window engineering checks with authored prices, not market data."""

from dataclasses import replace
from decimal import Decimal
import unittest

from strategies.market_data import Candle
from strategies.research import Config, run_backtest


START = 61
END = 300
FEE = 0.001
SLIPPAGE = 0.0005


def synthetic_candles():
    # Repeated rises/falls generate multiple round trips after MA(20, 60) warm-up.
    result = []
    for index in range(320):
        phase = index % 80
        close = 100 + (phase if phase < 40 else 80 - phase)
        opening = close + (1 if index % 2 else -1)
        result.append(Candle(
            1704067200 + index * 86400, opening, max(opening, close),
            min(opening, close), close,
        ))
    return result


class LongWindowResearchTests(unittest.TestCase):
    def test_future_prices_inside_window_do_not_change_settled_prefix(self):
        candles = synthetic_candles()
        config = Config(20, 60, max_daily_vol=0.03)
        baseline = run_backtest(candles, config, START, END, FEE, SLIPPAGE)
        for boundary in (175, 210, 260):
            with self.subTest(boundary=boundary):
                perturbed = candles[:boundary] + [
                    replace(c, open=c.open * 2, close=c.close * 2,
                            high=c.high * 2, low=c.low * 2)
                    for c in candles[boundary:]
                ]
                replay = run_backtest(perturbed, config, START, END, FEE, SLIPPAGE)
                prefix_length = boundary - START
                self.assertEqual(replay["equity"][:prefix_length], baseline["equity"][:prefix_length])
                self.assertNotEqual(replay["equity"][prefix_length:], baseline["equity"][prefix_length:])
                # Terminal liquidation is not a settled pre-boundary trade.
                def settled(result):
                    return [t for t in result["trades"] if t["exit_date"] < candles[boundary].date]
                self.assertTrue(settled(baseline))
                self.assertEqual(settled(replay), settled(baseline))

    def test_long_windows_replay_exactly_in_reverse_config_order(self):
        candles = synthetic_candles()
        configs = (Config(20, 60), Config(10, 40), Config(20, 60, max_daily_vol=0.00001))
        recorded = {}
        for config in configs:
            recorded[config] = run_backtest(candles, config, START, END, FEE, SLIPPAGE)
        self.assertGreaterEqual(recorded[configs[0]]["summary"]["completed_trades"], 2)
        self.assertGreater(recorded[configs[-1]]["summary"]["blocked_entries"], 0)
        self.assertEqual(recorded[configs[-1]]["trades"], [])
        self.assertNotEqual(recorded[configs[0]]["trades"], recorded[configs[1]]["trades"])
        for config in reversed(configs):
            with self.subTest(config=config):
                replay = run_backtest(candles, config, START, END, FEE, SLIPPAGE)
                self.assertEqual(len(replay["equity"]), END - START)
                self.assertEqual(replay, recorded[config])

    def assert_independent_cost_ledger(self, end, fee, slippage, expected_final,
                                       expected_fees, expected_drawdown):
        candles = synthetic_candles()
        actual = run_backtest(candles, Config(20, 60), START, end, float(fee), float(slippage))
        # The 20/60 moving-average crossover fill indices are calculated from the
        # authored triangular close series, not taken from the engine's trades.
        # Natural fills use the next open; index 299 has open 122 but close 121.
        forced = end == END
        exits = ((146, 113), (226, 113), (299, 121) if forced else (306, 113))
        capital = Decimal(10000)
        fees = Decimal(0)
        expected_equity = [capital] * (end - START)

        def close_to(actual_value, expected_value):
            self.assertAlmostEqual(actual_value, float(expected_value), places=8)

        self.assertEqual(len(actual["trades"]), 3)
        for j, (entry, (exit_index, raw_exit)) in enumerate(zip((106, 186, 266), exits)):
            trade = actual["trades"][j]
            entry_price = Decimal(125) * (1 + slippage)
            exit_price = Decimal(raw_exit) * (1 - slippage)
            buy_fee = capital * fee
            quantity = (capital - buy_fee) / entry_price
            gross_exit = quantity * exit_price
            sell_fee = gross_exit * fee
            proceeds = gross_exit - sell_fee
            self.assertEqual(trade["signal_date"], candles[entry - 1].date)
            self.assertEqual(trade["entry_date"], candles[entry].date)
            self.assertEqual(trade["exit_date"], candles[exit_index].date)
            self.assertIs(trade["forced"], forced and j == 2)
            self.assertEqual(trade["reason"], "period_end" if forced and j == 2 else "cross_down")
            for key, value in (
                ("capital", capital), ("quantity", quantity), ("entry_price", entry_price),
                ("exit_price", exit_price), ("buy_fee", buy_fee), ("sell_fee", sell_fee),
                ("pnl", proceeds - capital),
            ):
                with self.subTest(trade=j + 1, field=key):
                    close_to(trade[key], value)
            for idx in range(entry, exit_index):
                expected_equity[idx - START] = quantity * Decimal(candles[idx].close)
            next_entry = (186, 266, end)[j]
            for idx in range(exit_index, next_entry):
                expected_equity[idx - START] = proceeds
            fees += buy_fee + sell_fee
            capital = proceeds

        summary = actual["summary"]
        self.assertEqual(summary["completed_trades"], 2 if forced else 3)
        self.assertEqual(summary["terminal_liquidations"], int(forced))
        self.assertEqual(summary["final"], expected_final)
        self.assertEqual(summary["fees_paid"], expected_fees)
        self.assertEqual(summary["fees_paid"], float(round(fees, 6)))
        self.assertEqual(summary["final"], float(round(capital, 6)))
        self.assertEqual(len(actual["equity"]), end - START)
        for idx, (value, expected) in enumerate(zip(actual["equity"], expected_equity)):
            with self.subTest(candle=START + idx):
                close_to(value, expected)
        # The first held crest (candle 120, close 140) is the high-water mark.
        # Every later crest uses less capital after a losing round trip. The
        # low is the last settlement (forced close 299 or natural exit 306).
        # Derive the risk metric from these two ledger points, not engine equity
        # or a copy of the engine's running-peak algorithm.
        first_quantity = Decimal(10000) * (1 - fee) / (Decimal(125) * (1 + slippage))
        peak = first_quantity * Decimal(140)
        self.assertGreater(peak, Decimal(10000))
        self.assertEqual(expected_equity.index(max(expected_equity)), 120 - START)
        self.assertEqual(expected_equity.index(min(expected_equity)), end - 1 - START)
        self.assertAlmostEqual(max(expected_equity), peak, places=20)
        self.assertEqual(min(expected_equity), capital)
        self.assertEqual(summary["max_dd_pct"], expected_drawdown)
        self.assertEqual(summary["max_dd_pct"], float(round(100 * (1 - capital / peak), 4)))
        close_to(sum(trade["pnl"] for trade in actual["trades"]), capital - Decimal(10000))

    def test_long_window_cost_matrix_and_terminal_cash_reconcile(self):
        for fee, slippage, final, fees, drawdown in (
            ("0", "0", 7910.650880, 0, 29.3692),
            ("0.001", "0", 7863.305476, 52.211254, 29.7216),
            ("0", "0.0005", 7886.954488, 0, 29.5456),
            ("0.001", "0.0005", 7839.750908, 52.137090, 29.8971),
            ("0.002", "0.001", 7769.439661, 103.880405, 30.4215),
        ):
            with self.subTest(fee=fee, slippage=slippage):
                self.assert_independent_cost_ledger(END, Decimal(fee), Decimal(slippage),
                                                    final, fees, drawdown)

    def test_extended_window_exits_at_open_without_a_second_terminal_charge(self):
        self.assert_independent_cost_ledger(307, Decimal("0.001"), Decimal("0.0005"),
                                            7321.420269, 51.618241, 34.5320)

    def test_later_high_cannot_increase_earlier_drawdown(self):
        # The crossover at index 3 buys 100 units at index 4's open of 100.
        # At index 5, equity has fallen 2000 from its then-peak of 12000.
        # The two later highs have no subsequent decline: the global peak
        # cannot be paired with the earlier trough (which gives 37.5% or 50%).
        for later_high in (160, 200):
            with self.subTest(later_high=later_high):
                closes = [100, 100, 100, 102, 120, 100, later_high, later_high]
                candles = [
                    Candle(1704067200 + index * 86400, opening,
                           max(opening, close), min(opening, close), close)
                    for index, close in enumerate(closes)
                    for opening in (100 if index == 4 else close,)
                ]
                result = run_backtest(candles, Config(2, 3), 4, 8, 0, 0)

                self.assertEqual(result["equity"], [12000, 10000, 100 * later_high, 100 * later_high])
                self.assertEqual(result["summary"]["max_dd_pct"], 16.6667)
                self.assertEqual(result["summary"]["terminal_liquidations"], 1)
                self.assertEqual(len(result["trades"]), 1)
                self.assertEqual(result["trades"][0]["entry_date"], candles[4].date)
                self.assertEqual(result["trades"][0]["exit_date"], candles[7].date)

    def test_long_window_blocked_entries_keep_cash_but_not_benchmark_flat(self):
        candles = synthetic_candles()
        config = Config(20, 60, max_daily_vol=0.00001)
        # The first open is 120 (close 119); the last close is 121 (open 122).
        # Buy-and-hold uses its own two costed fills even without strategy fills.
        self.assertEqual((candles[START].open, candles[END - 1].close), (120, 121))
        for fee, slippage, benchmark_pct in (("0", "0", 0.8333),
                                               ("0.001", "0.0005", 0.5312)):
            with self.subTest(fee=fee, slippage=slippage):
                f, s = Decimal(fee), Decimal(slippage)
                result = run_backtest(candles, config, START, END, float(f), float(s))
                summary = result["summary"]
                expected = 100 * (Decimal(121) / Decimal(120)
                                  * (1 - f) ** 2 * (1 - s) / (1 + s) - 1)
                self.assertEqual(summary["blocked_entries"], 3)
                self.assertEqual(result["trades"], [])
                self.assertEqual(result["equity"], [10000.0] * (END - START))
                for key, value in (
                    ("initial", 10000.0), ("final", 10000.0), ("return_pct", 0.0),
                    ("max_dd_pct", 0.0), ("fees_paid", 0.0), ("completed_trades", 0),
                    ("terminal_liquidations", 0),
                ):
                    with self.subTest(field=key):
                        self.assertEqual(summary[key], value)
                self.assertIsNone(summary["win_rate_pct"])
                self.assertEqual(summary["buy_hold_pct"], benchmark_pct)
                self.assertEqual(summary["buy_hold_pct"], float(round(expected, 4)))
