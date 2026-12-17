"""Bind synthetic spot candle rows to explicit, offline receipt metadata.

An array row has no venue or instrument identifier. The receipt must come
from the caller's independently held request/response context. These checks
detect mismatches, not false claims about a receipt's origin.
"""
from dataclasses import dataclass

from research.mer1_spot_wire_time import SpotWireTime, parse_spot_wire_time


_SPOT_TRADE_PATH = {
    "binance": "/api/v3/klines",
    "bybit": "/v5/market/kline",
    "okx": "/api/v5/market/candles",
}


@dataclass(frozen=True)
class SpotCandleOrigin:
    """Explicit metadata: instrument and interval are venue-native strings."""

    venue: str
    path: str
    market: str
    price_type: str
    instrument: str
    wire_interval: str

    def __post_init__(self) -> None:
        for field in (
            "venue", "path", "market", "price_type", "instrument", "wire_interval"
        ):
            value = getattr(self, field)
            if type(value) is not str or not value or value != value.strip():
                raise ValueError(f"invalid origin {field}")


def parse_spot_receipt_time(
    row: list, *, expected: SpotCandleOrigin, received: SpotCandleOrigin,
    observed_at_ms: int, derived_delay_ms: int,
) -> SpotWireTime:
    """Reject mismatched provenance before handing off to the time mapper."""
    if type(expected) is not SpotCandleOrigin or type(received) is not SpotCandleOrigin:
        raise ValueError("expected and received origin metadata are required")
    for field in (
        "venue", "path", "market", "price_type", "instrument", "wire_interval"
    ):
        if getattr(expected, field) != getattr(received, field):
            raise ValueError(f"receipt {field} does not match request")
    if _SPOT_TRADE_PATH.get(received.venue) != received.path:
        raise ValueError("unsupported spot trade endpoint")
    if received.market != "spot" or received.price_type != "trade":
        raise ValueError("only explicit spot trade candles are supported")
    return parse_spot_wire_time(
        received.venue, row, wire_interval=received.wire_interval,
        observed_at_ms=observed_at_ms, derived_delay_ms=derived_delay_ms,
    )
