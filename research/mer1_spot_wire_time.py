"""Offline REST spot trade-candle time fields only (no transport or prices).

The caller must identify the endpoint, market, instrument and UTC request from
response provenance; a row cannot identify them. Closure is not publication.
"""
from dataclasses import dataclass

from research.mer1_bar_window import BarWindow


_WIRE = {
    "binance": (12, {"1m": "1m", "1h": "1h"}),
    "bybit": (7, {"1": "1m", "60": "1h"}),
    "okx": (9, {"1m": "1m", "1H": "1h"}),
}


@dataclass(frozen=True)
class SpotWireTime:
    window: BarWindow
    closed: bool
    closure_evidence: str


def _string_ms(value: object) -> int:
    if type(value) is not str or not (1 <= len(value) <= 19) or not (
        value.isascii() and value.isdecimal()
    ):
        raise ValueError("expected an ASCII decimal millisecond timestamp")
    return int(value)


def parse_spot_wire_time(
    venue: str, row: list, *, wire_interval: str,
    observed_at_ms: int, derived_delay_ms: int,
) -> SpotWireTime:
    """Map one JSON spot REST row; delay is required for feeds without confirm."""
    if not isinstance(venue, str) or venue not in _WIRE:
        raise ValueError("unsupported venue")
    length, intervals = _WIRE[venue]
    if not isinstance(wire_interval, str) or wire_interval not in intervals:
        raise ValueError("unsupported venue interval")
    if type(row) is not list or len(row) != length:
        raise ValueError("unexpected spot candle row shape")
    if type(observed_at_ms) is not int or observed_at_ms < 0:
        raise ValueError("observed_at_ms must be nonnegative integer milliseconds")
    if type(derived_delay_ms) is not int or derived_delay_ms < 0:
        raise ValueError("derived_delay_ms must be nonnegative integer milliseconds")

    interval = intervals[wire_interval]
    if venue == "binance":
        window = BarWindow.from_inclusive_close(row[0], interval, row[6])
    else:
        window = BarWindow(_string_ms(row[0]), interval)

    if venue == "okx":
        confirm = row[8]
        if type(confirm) is not str or confirm not in ("0", "1"):
            raise ValueError("invalid OKX confirmation marker")
        return SpotWireTime(
            window, window.is_closed(observed_at_ms, source_confirmed=confirm == "1"),
            "source_confirmed" if confirm == "1" else "source_unconfirmed",
        )

    closed = window.is_closed(observed_at_ms) and (
        observed_at_ms >= window.end_ms + derived_delay_ms
    )
    return SpotWireTime(window, closed, "derived_elapsed")
