"""Pure UTC bar geometry for MER-1 offline adapters.

Closing is not publication, receipt, or research visibility. Callers must
retain and evaluate those independent timestamps outside this module.
"""
from dataclasses import dataclass


_WIDTH_MS = {"1m": 60_000, "1h": 3_600_000}


def _epoch_ms(value: int, field: str) -> None:
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be a nonnegative integer in UTC milliseconds")


@dataclass(frozen=True)
class BarWindow:
    """A supported, fixed-width UTC half-open interval."""

    open_ms: int
    interval: str

    def __post_init__(self) -> None:
        _epoch_ms(self.open_ms, "open_ms")
        if not isinstance(self.interval, str) or self.interval not in _WIDTH_MS:
            raise ValueError("Only UTC-aligned 1m and 1h intervals are supported")
        if self.open_ms % _WIDTH_MS[self.interval]:
            raise ValueError("open_ms must align to the UTC interval")

    @property
    def end_ms(self) -> int:
        return self.open_ms + _WIDTH_MS[self.interval]

    @classmethod
    def from_inclusive_close(cls, open_ms: int, interval: str, close_ms: int) -> "BarWindow":
        """Validate a source that explicitly reports the final included millisecond."""
        _epoch_ms(close_ms, "close_ms")
        window = cls(open_ms, interval)
        if close_ms != window.end_ms - 1:
            raise ValueError("close_ms does not match the last included millisecond")
        return window

    def is_closed(self, as_of_ms: int, *, source_confirmed: bool | None = None) -> bool:
        """Check elapsed geometry and honor an explicit unclosed source marker.

        None is only for a feed without a confirmation field. Adapters for
        feeds with a required marker must validate it before calling.
        """
        _epoch_ms(as_of_ms, "as_of_ms")
        if source_confirmed is not None and type(source_confirmed) is not bool:
            raise ValueError("source_confirmed must be bool or None")
        return as_of_ms >= self.end_ms and source_confirmed is not False
