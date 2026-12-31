"""PURE. The prices file the page uses to value simulated positions without asking Yahoo.

For every company that has a completed close and a stated currency: the close, the currency as
quoted, the date and the name; the pound rate of each currency with its date; and share-split
events. The checks stay here, on the server (completed bars only, pence against pounds, the 3x
rule, the 10-day rule), and their results are published so that the page applies them
without working them out again.
"""
from __future__ import annotations

from datetime import date, datetime

from . import config
from .fx import Rates
from .markets import MINOR_UNITS, PriceFrame, drop_incomplete
from .metrics import num

COLUMNS = ["ticker", "name", "currency", "close", "date", "flag"]
FLAG_OK, FLAG_STALE, FLAG_SUSPECT = "", "stale", "suspect"


def _stamp(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def completed_closes(frame: PriceFrame | None, ticker: str, now: datetime) -> list:
    """Completed bars with a finite price above zero, oldest first."""
    bars = []
    for bar in (frame.close if frame else None) or []:
        value = num(bar[1])
        if value is not None and value > 0:
            bars.append((bar[0], value))
    return drop_incomplete(bars, ticker, now)


def price_flag(closes: list, now: datetime) -> str:
    """`stale`: the last completed close is over 10 days old. `suspect`: it is more than 3
    times, or less than a third of, the completed close before it (exactly 3 times is
    allowed; with nothing to compare, the price is accepted). Otherwise an empty string.

    Both closes come from one download, so Yahoo has already restated them for splits.
    """
    if (now.date() - closes[-1][0]).days > config.MAX_PRICE_AGE_DAYS:
        return FLAG_STALE
    if len(closes) >= 2:
        ratio = closes[-1][1] / closes[-2][1]
        if ratio > config.GLITCH_RATIO or ratio < 1 / config.GLITCH_RATIO:
            return FLAG_SUSPECT
    return FLAG_OK


def split_events(frame: PriceFrame | None, start: date) -> list:
    """[[date, ratio]] on or after `start`, oldest first. A ratio of 2 is a 2-for-1 split."""
    out = []
    for day, ratio in sorted((frame.splits if frame else None) or []):
        ratio = num(ratio)
        if ratio is not None and ratio > 0 and ratio != 1 and day >= start:
            out.append([day.isoformat(), round(ratio, 8) + 0.0])
    return out


def build(names: dict, currencies: dict, frames: dict, rates: Rates, now: datetime,
          start: date) -> dict:
    """The whole file. `names` is {ticker: name} for the tickers that may be listed (the
    universe); `currencies` is {ticker: quote currency as Yahoo states it}."""
    rows, splits = [], {}
    for ticker in sorted(names):
        frame = frames.get(ticker)
        events = split_events(frame, start)
        if events:
            splits[ticker] = events
        currency = currencies.get(ticker)
        closes = completed_closes(frame, ticker, now)
        if not closes or not isinstance(currency, str) or not currency:
            continue
        day, close = closes[-1]
        name = names[ticker]
        rows.append([ticker, name if isinstance(name, str) and name else ticker, currency,
                     round(close, 6) + 0.0, day.isoformat(), price_flag(closes, now)])
    return {
        "schema": 1, "run_date": now.date().isoformat(), "generated_at": _stamp(now),
        "fx": {ccy: [rates.rates[ccy], rates.dates.get(ccy)]
               for ccy in sorted(rates.rates) if ccy != "GBP"},
        "minor_units": {ccy: [major, divisor]
                        for ccy, (major, divisor) in sorted(MINOR_UNITS.items())},
        "columns": list(COLUMNS), "rows": rows,
        "splits_from": start.isoformat(), "splits": splits,
    }
