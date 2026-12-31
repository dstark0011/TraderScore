"""PURE. Conversion to GBP. Rates are pounds per one major unit of a currency."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime

from . import config
from .markets import split_unit


@dataclass
class Rates:
    rates: dict[str, float] = field(default_factory=lambda: {"GBP": 1.0})
    dates: dict[str, str] = field(default_factory=dict)

    @property
    def date(self) -> str | None:
        return max(self.dates.values()) if self.dates else None

    def get(self, ccy: str) -> float | None:
        return self.rates.get(ccy)

    def usable(self) -> bool:
        return any(c != "GBP" for c in self.rates)

    def to_json(self) -> dict:
        return {"schema": 1, "date": self.date,
                "rates": {c: {"rate": self.rates[c], "date": self.dates.get(c)}
                          for c in sorted(self.rates) if c != "GBP"}}

    @classmethod
    def from_json(cls, obj) -> "Rates":
        out = cls()
        items = obj.get("rates") if isinstance(obj, dict) else None
        if not isinstance(items, dict):
            return out
        for ccy, item in items.items():
            if not isinstance(item, dict):
                continue
            rate, day = item.get("rate"), item.get("date")
            if _positive(rate) and _is_date(day):
                out.rates[ccy] = float(rate)
                out.dates[ccy] = day
        return out


def _positive(x) -> bool:
    return (isinstance(x, (int, float)) and not isinstance(x, bool)
            and math.isfinite(x) and x > 0)


def _is_date(text) -> bool:
    try:
        date.fromisoformat(text)
        return True
    except (TypeError, ValueError):
        return False


def _iso(day) -> str:
    return day.isoformat() if hasattr(day, "isoformat") else str(day)


def build_rates(quotes: dict, cached: Rates | None, now: datetime) -> Rates:
    """`quotes` is {ccy: (units of ccy per pound, date)} from Yahoo `GBPxxx=X`."""
    cached = cached or Rates()
    today = now.date()
    out = Rates()
    for ccy in sorted(set(quotes) | set(cached.rates)):
        if ccy == "GBP":
            continue
        old = cached.rates.get(ccy)
        old_age = None
        if old is not None and _is_date(cached.dates.get(ccy)):
            old_age = (today - date.fromisoformat(cached.dates[ccy])).days
        quote = quotes.get(ccy)
        accepted = False
        if quote is not None and _positive(quote[0]) and quote[1] is not None:
            rate = 1.0 / float(quote[0])
            jump_checked = old is not None and old_age is not None \
                and old_age < config.FX_JUMP_CHECK_DAYS
            if not (jump_checked and abs(rate / old - 1.0) > config.FX_MAX_JUMP):
                out.rates[ccy] = rate
                out.dates[ccy] = _iso(quote[1])
                accepted = True
        if not accepted and old is not None and old_age is not None \
                and old_age <= config.FX_CACHE_MAX_DAYS:
            out.rates[ccy] = old
            out.dates[ccy] = cached.dates[ccy]
    return out


def to_gbp(amount, ccy, rates: Rates):
    """For PRICES: applies the pence (or cents) division first."""
    if amount is None or ccy is None:
        return None
    major, divisor = split_unit(ccy)
    rate = rates.get(major)
    if rate is None:
        return None
    return amount / divisor * rate


def major_to_gbp(amount, ccy, rates: Rates):
    """For MARKET CAP and STATEMENT TOTALS: whole units even when `ccy` is GBp."""
    if amount is None or ccy is None:
        return None
    rate = rates.get(split_unit(ccy)[0])
    if rate is None:
        return None
    return amount * rate
