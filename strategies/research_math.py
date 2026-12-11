"""Isolated offline research primitives; not connected to a strategy or data feed."""

import math
from statistics import NormalDist


_PERIODS = {"calendar_day": 365, "trading_day": 252, "month": 12}
_NORMAL = NormalDist()
_EULER_GAMMA = 0.5772156649015329


def _periods(frequency):
    if frequency not in _PERIODS:
        raise ValueError("Choose calendar_day, trading_day or month explicitly")
    return _PERIODS[frequency]


def equal_weight_equity(rows, *, initial, rebalance_every=None):
    """Gross close marks with all assets equally funded at first close.

    With no rebalance, quantities stay fixed. With a positive interval, rebalance
    after each interval's close mark; new units affect only subsequent marks.
    Rows are synchronized positive prices; there are no costs or settlement.
    """
    if not math.isfinite(initial) or initial <= 0:
        raise ValueError("Initial capital must be finite and positive")
    if rebalance_every is not None and (type(rebalance_every) is not int or rebalance_every < 1):
        raise ValueError("Rebalance interval must be a positive integer or None")
    equity, units = [], None
    for index, row in enumerate(rows):
        row = tuple(row)
        if (not row or (units is not None and len(row) != len(units))
                or any(not math.isfinite(price) or price <= 0 for price in row)):
            raise ValueError("Require synchronized finite positive prices")
        if units is None:
            value = initial
        else:
            value = math.fsum(unit * price for unit, price in zip(units, row))
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Equity must be finite and positive")
        equity.append(value)
        if units is None or (rebalance_every is not None and index % rebalance_every == 0):
            units = tuple((value / len(row)) / price for price in row)
            if any(not math.isfinite(unit) or unit <= 0 for unit in units):
                raise ValueError("Position units must be finite and positive")
    if not equity:
        raise ValueError("Require at least one price row")
    return equity


def annualized_return(initial, final, *, return_periods, frequency):
    """Geometric annualization over a count of observed return intervals."""
    periods_in_year = _periods(frequency)
    if type(return_periods) is not int or return_periods < 1:
        raise ValueError("Return interval count must be a positive integer")
    if any(not math.isfinite(v) or v <= 0 for v in (initial, final)):
        raise ValueError("Initial and final equity must be finite and positive")
    return math.expm1((math.log(final) - math.log(initial)) * (periods_in_year / return_periods))


def sharpe_per_period(annualized_sharpe, *, frequency):
    """Undo square-root annualization under that convention, not resampling."""
    if not math.isfinite(annualized_sharpe):
        raise ValueError("Sharpe ratio must be finite")
    return annualized_sharpe / math.sqrt(_periods(frequency))


def probabilistic_sharpe(*, period_sharpe, period_benchmark, observations,
                         skewness, pearson_kurtosis):
    """PSR on the return observation scale; kurtosis is raw, not excess."""
    if type(observations) is not int or observations < 2:
        raise ValueError("PSR requires at least two observations")
    if any(not math.isfinite(v) for v in (period_sharpe, period_benchmark,
                                          skewness, pearson_kurtosis)):
        raise ValueError("PSR inputs must be finite")
    if pearson_kurtosis < 1 or abs(skewness) > math.sqrt(pearson_kurtosis - 1):
        raise ValueError("Inconsistent skewness and Pearson kurtosis")
    variance_factor = 1 - skewness * period_sharpe + (
        (pearson_kurtosis - 1) / 4 * period_sharpe ** 2)
    if not math.isfinite(variance_factor) or variance_factor <= 0:
        raise ValueError("PSR variance factor must be finite and positive")
    z = (period_sharpe - period_benchmark) * math.sqrt(observations - 1) / math.sqrt(variance_factor)
    return 0.5 * math.erfc(-z / math.sqrt(2))


def deflated_sharpe(*, period_sharpe, period_trial_std, independent_trials,
                    observations, skewness, pearson_kurtosis):
    """DSR with an explicit independent-trial count; zero-mean null.

    Trial standard deviation and observed Sharpe must be per observation.
    The expected-maximum normal quantile formula is an approximation.
    """
    if type(independent_trials) is not int or not 1 <= independent_trials <= 2**50:
        raise ValueError("Independent trial count outside supported range")
    if not math.isfinite(period_trial_std) or period_trial_std < 0:
        raise ValueError("Trial Sharpe standard deviation must be finite and nonnegative")
    benchmark = 0.0
    if independent_trials > 1 and period_trial_std:
        n = independent_trials
        expected_max = -((1 - _EULER_GAMMA) * _NORMAL.inv_cdf(1 / n)
                         + _EULER_GAMMA * _NORMAL.inv_cdf(1 / (n * math.e)))
        benchmark = period_trial_std * expected_max
    return probabilistic_sharpe(period_sharpe=period_sharpe, period_benchmark=benchmark,
                                observations=observations, skewness=skewness,
                                pearson_kurtosis=pearson_kurtosis)


def bh_adjust(pvalues):
    """Benjamini–Hochberg adjusted p-values in the caller's original order."""
    values = tuple(pvalues)
    if any(not math.isfinite(p) or not 0 <= p <= 1 for p in values):
        raise ValueError("P-values must be finite and in [0, 1]")
    result = [0.0] * len(values)
    running_min = 1.0
    for rank, index in reversed(list(enumerate(sorted(range(len(values)), key=values.__getitem__), 1))):
        running_min = min(running_min, values[index] * len(values) / rank)
        result[index] = running_min
    return result
