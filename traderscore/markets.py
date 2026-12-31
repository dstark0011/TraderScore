"""PURE. Completed-bar and currency-unit rules."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import config

Series = list  # list[tuple[date, float]], ascending by date


@dataclass
class PriceFrame:
    close: Series = field(default_factory=list)
    adj_close: Series = field(default_factory=list)
    splits: Series = field(default_factory=list)      # (date, ratio)


@dataclass
class Quote:
    currency: str | None
    bars: Series = field(default_factory=list)        # raw closes, may end with a partial bar
    splits: Series = field(default_factory=list)      # (date, ratio)


_MINOR_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}


def split_unit(ccy: str) -> tuple[str, int]:
    """Case-sensitive: GBp is pence, GBP is pounds."""
    return _MINOR_UNITS.get(ccy, (ccy, 1))


def suffix_of(ticker: str) -> str:
    if "." in ticker:
        suffix = "." + ticker.rsplit(".", 1)[1]
        if suffix in config.EXCHANGES:
            return suffix
    return ""


def exchange_tz(ticker: str) -> ZoneInfo:
    return ZoneInfo(config.EXCHANGES[suffix_of(ticker)][0])


def bar_complete_at(ticker: str, bar_date: date) -> datetime:
    """The moment from which the bar for `bar_date` counts as complete."""
    zone, close = config.EXCHANGES[suffix_of(ticker)]
    hour, minute = (int(x) for x in close.split(":"))
    local = datetime.combine(bar_date, time(hour, minute), tzinfo=ZoneInfo(zone))
    return local + timedelta(minutes=config.CLOSE_GRACE_MINUTES)


def drop_incomplete(series: Series, ticker: str, now: datetime) -> Series:
    """Remove trailing bars that are not yet complete, including bars dated in the future."""
    out = list(series)
    while out and now < bar_complete_at(ticker, out[-1][0]):
        out.pop()
    return out


def on_or_before(series: Series, day: date, max_gap_days: int = 10):
    """Latest (date, value) dated on or before `day`, at most `max_gap_days` earlier."""
    if not series:
        return None
    i = bisect_right([d for d, _ in series], day)
    if i == 0:
        return None
    found = series[i - 1]
    if (day - found[0]).days > max_gap_days:
        return None
    return found
