"""Long-window engineering checks with authored prices, not market data."""

from dataclasses import replace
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
