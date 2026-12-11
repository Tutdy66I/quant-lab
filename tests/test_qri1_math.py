"""Hand-checkable QRI-1 cases. No market data, search or Walk-forward."""
import math
import unittest

from strategies.research import Config, run_backtest
from strategies.research_math import (
    annualized_return, bh_adjust, deflated_sharpe, equal_weight_equity,
    probabilistic_sharpe, sharpe_per_period,
)
from test_research import candles_from_prices


class ResearchMathTests(unittest.TestCase):
    def test_fixed_units_and_rebalance_have_distinct_equity(self):
        prices = [(10, 10), (20, 10), (10, 20)]
        # Start with 5 units each. After the second mark, rebalance 75 into each:
        # 3.75 and 7.5 units, worth 37.5 + 150 on the last mark.
        self.assertEqual(equal_weight_equity(prices, initial=100), [100, 150, 150])
        self.assertEqual(equal_weight_equity(prices, initial=100, rebalance_every=1),
                         [100, 150, 187.5])
        self.assertEqual(equal_weight_equity(prices, initial=100, rebalance_every=2),
                         [100, 150, 150])
        with self.assertRaises(ValueError):
            equal_weight_equity([(10, 10), (20,)], initial=100)

    def test_explicit_return_periods_and_geometric_annualization(self):
        for frequency, intervals in (("calendar_day", 365), ("trading_day", 252), ("month", 12)):
            with self.subTest(frequency=frequency):
                self.assertAlmostEqual(annualized_return(100, 121, return_periods=intervals,
                                                        frequency=frequency), .21)
        self.assertAlmostEqual(annualized_return(100, 110, return_periods=6,
                                                frequency="month"), .21)
        with self.assertRaises(ValueError):
            annualized_return(100, 110, return_periods=6, frequency="daily")

    def test_sharpe_uses_observation_unit_and_pearson_kurtosis(self):
        for frequency, periods in (("calendar_day", 365), ("trading_day", 252), ("month", 12)):
            with self.subTest(frequency=frequency):
                self.assertAlmostEqual(sharpe_per_period(math.sqrt(periods) / 2, frequency=frequency), .5)
        # SR=.5, benchmark=.125, n=5, skew=.5, raw kurtosis=3:
        # variance factor=.875, z=.75/sqrt(.875), Phi(z)=.7886609629…
        actual = probabilistic_sharpe(period_sharpe=.5, period_benchmark=.125,
                                      observations=5, skewness=.5, pearson_kurtosis=3)
        self.assertAlmostEqual(actual, .7886609629, places=8)
        with self.assertRaises(ValueError):
            probabilistic_sharpe(period_sharpe=.5, period_benchmark=.125,
                                 observations=5, skewness=.5, pearson_kurtosis=0)

    def test_deflation_raises_the_null_benchmark_in_period_units(self):
        args = dict(period_sharpe=.25, period_trial_std=.2, observations=25,
                    skewness=0, pearson_kurtosis=3)
        # q(.9)=1.2815515655, q(1−1/(10e))=1.7892417646.
        # Null SR≈.31491966; with variance factor=1.03125, Phi(z)≈.37707035.
        self.assertAlmostEqual(deflated_sharpe(independent_trials=10, **args), .3770703514, places=8)
        self.assertGreater(deflated_sharpe(independent_trials=1, **args), .88)
        with self.assertRaises(ValueError):
            deflated_sharpe(independent_trials=0, **args)

    def test_bh_restores_order_and_applies_suffix_minimum(self):
        # Sorted rank-scaled p: .04, .08, .053333…, 1.
        self.assertEqual(bh_adjust([.04, 1, .01, .04]), [.16/3, 1, .04, .16/3])
        self.assertEqual(bh_adjust([]), [])
        with self.assertRaises(ValueError):
            bh_adjust([.05, math.nan])

    def test_cash_does_not_earn_entry_gap_but_position_takes_exit_gap(self):
        # Signal close 120 -> buy at 150; first mark 120 is -20%, not +25%.
        # 80 -> next open 90 belongs to the still-held position: 5333⅓ -> 6000.
        candles = candles_from_prices([100, 100, 100, 120, 120, 80, 80],
                                     [100, 100, 100, 110, 150, 110, 90])
        result = run_backtest(candles, Config(2, 3), 4, fee=0, slippage=0)
        trade, = result["trades"]
        for value, expected in zip(result["equity"], [8000, 16000/3, 6000], strict=True):
            self.assertAlmostEqual(value, expected)
        first, second, last = result["equity"]
        self.assertAlmostEqual(first / 10000 - 1, -.2)
        self.assertAlmostEqual(last / second - 1, .125)
        self.assertEqual(result["summary"]["final"], 6000)
        self.assertEqual((trade["entry_price"], trade["exit_price"]), (150, 90))
        self.assertFalse(trade["forced"])
