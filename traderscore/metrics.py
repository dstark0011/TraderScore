"""PURE. Per-company metrics and momentum."""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import config
from .fx import Rates, major_to_gbp
from .markets import PriceFrame, drop_incomplete, on_or_before, split_unit


def num(x) -> float | None:
    """A finite float, or None. Booleans, NaN, infinities and strings such as "Infinity" are None."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, str):
        try:
            x = float(x.strip())
        except ValueError:
            return None
    try:
        value = float(x)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def months_before(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) - months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


@dataclass
class Momentum:
    mom_12_1: float | None = None
    mom_6: float | None = None
    stale: bool = False
    glitch: bool = False
    last_date: date | None = None


def momentum(adj_close: list, now: datetime) -> Momentum:
    """`adj_close` holds completed bars only. Raw (unbounded) returns; bounds are applied later."""
    out = Momentum()
    if not adj_close:
        out.stale = True
        return out
    t, a_t = adj_close[-1]
    out.last_date = t
    if (now.date() - t).days > config.MAX_PRICE_AGE_DAYS:
        out.stale = True
        return out
    window_start = months_before(t, 13)
    previous = None
    for day, value in adj_close:
        if day >= window_start and previous is not None and previous > 0 and value > 0:
            ratio = value / previous
            if ratio > config.GLITCH_RATIO or ratio < 1 / config.GLITCH_RATIO:
                out.glitch = True
                return out
        previous = value
    m1 = on_or_before(adj_close, months_before(t, 1))
    m6 = on_or_before(adj_close, months_before(t, 6))
    m12 = on_or_before(adj_close, months_before(t, 12))
    if m1 and m12 and m12[1] > 0:
        out.mom_12_1 = m1[1] / m12[1] - 1
    if m6 and m6[1] > 0:
        out.mom_6 = a_t / m6[1] - 1
    return out


def _mcap(rec: dict, closes: list, rates: Rates):
    """(market cap in GBP, failure reason). A market cap that is not positive is no market cap."""
    ccy, mcap = rec.get("ccy"), num(rec.get("mcap"))
    if mcap is None or mcap <= 0:
        return None, "no_market_cap"
    if not closes:
        return None, "stale_price"
    px_date = rec.get("px_date")
    try:
        px_day = date.fromisoformat(px_date)
    except (TypeError, ValueError):
        return None, "stale_price"
    base = on_or_before(closes, px_day)
    latest = closes[-1]
    if base is None or base[1] <= 0 or latest[1] <= 0:
        return None, "stale_price"
    factor = latest[1] / base[1]
    low, high = config.MCAP_FACTOR_RANGE
    if not low <= factor <= high:        # written this way so that NaN fails too
        return None, "price_jump"
    value = major_to_gbp(mcap * factor, split_unit(ccy)[0], rates)
    if value is None:
        return None, "no_fx"
    if not math.isfinite(value) or value <= 0:
        return None, "no_market_cap"
    return value, None


def current_mcap_gbp(rec: dict, closes: list, rates: Rates) -> float | None:
    """mcap x latest close / close on or before px_date, in pounds. None if it cannot be trusted."""
    return _mcap(rec, closes, rates)[0]


@dataclass
class Evaluation:
    reason: str | None = None            # first price/unit/FX failure, in screening order
    metrics: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)
    out_of_range: int = 0
    mcap_gbp: float | None = None
    ebitda_gbp: float | None = None
    fcf_gbp: float | None = None
    rev_gbp: float | None = None
    net_debt_ebitda: float | None = None
    price: float | None = None
    price_date: str | None = None
    one_off_income: bool = False         # net income above EBITDA


def _bounded(name: str, value, ev: Evaluation):
    """The value if it is inside its valid range. NaN and infinities are out of range."""
    if value is None:
        return None
    low, high = config.METRIC_BOUNDS[name]
    if not math.isfinite(value) \
            or (low is not None and value < low) or (high is not None and value > high):
        ev.out_of_range += 1
        return None
    return value


def _positive_bars(series) -> list:
    """Bars with a finite price above zero. Anything else cannot be divided by or compared."""
    out = []
    for bar in series or []:
        value = num(bar[1])
        if value is not None and value > 0:
            out.append((bar[0], value))
    return out


def evaluate(rec: dict, frame: PriceFrame | None, rates: Rates, ticker: str,
             now: datetime) -> Evaluation:
    """All metrics for one company. `rec` must already have its required fields.

    Every division here has a divisor that was checked to be finite and above zero (or, for
    net debt / EBITDA, not zero) first; a figure that fails its check makes the metric missing
    or the company unscored, never an exception.
    """
    ev = Evaluation()
    ccy, fccy = rec.get("ccy"), rec.get("fccy")
    if not isinstance(ccy, str) or not isinstance(fccy, str):
        ev.reason = "no_currency"
        return ev
    for major in (split_unit(ccy)[0], split_unit(fccy)[0]):
        rate = num(rates.get(major))
        if rate is None or rate <= 0:
            ev.reason = "no_fx"
            return ev
    raw_mcap = num(rec.get("mcap"))
    if raw_mcap is None or raw_mcap <= 0:
        ev.reason = "no_market_cap"
        return ev

    closes = drop_incomplete(_positive_bars(frame.close), ticker, now) if frame else []
    adj = drop_incomplete(_positive_bars(frame.adj_close), ticker, now) if frame else []
    mom = momentum(adj, now)
    if not closes or mom.stale or (now.date() - closes[-1][0]).days > config.MAX_PRICE_AGE_DAYS:
        ev.reason = "stale_price"
        return ev
    ev.price, ev.price_date = closes[-1][1], closes[-1][0].isoformat()

    mcap, why = _mcap(rec, closes, rates)
    if mcap is None:
        ev.reason = why
        return ev
    ev.mcap_gbp = mcap

    shares, px = num(rec.get("shares")), num(rec.get("px"))
    if shares is not None and px is not None and shares > 0 and px > 0:
        implied = shares * px / split_unit(ccy)[1]
        if implied > 0 and math.isfinite(implied):
            ratio = raw_mcap / implied
            low, high = config.UNIT_RATIO_RANGE
            if ratio > high or ratio < low:
                ev.reason = "unit_mismatch"
                return ev
    if mom.glitch:                       # a one-day move above 3x or below 1/3: untrustworthy
        ev.reason = "price_glitch"
        return ev

    def total(key):
        return major_to_gbp(num(rec.get(key)), fccy, rates)

    ebitda, fcf, ni, rev = total("ebitda"), total("fcf"), total("ni"), total("rev")
    debt = total("debt")
    cash = total("cash") or 0.0          # missing cash is treated as 0 (conservative)
    ev.ebitda_gbp, ev.fcf_gbp, ev.rev_gbp = ebitda, fcf, rev

    m: dict = {}
    m["roe"] = _bounded("roe", num(rec.get("roe")), ev)
    m["roa"] = _bounded("roa", num(rec.get("roa")), ev)
    m["op_margin"] = _bounded("op_margin", num(rec.get("opm")), ev)
    conv = fcf / ni if (fcf is not None and ni is not None and ni > 0) else None
    conv = _bounded("cash_conv", conv, ev)
    m["cash_conv"] = min(conv, config.CASH_CONV_CAP) if conv is not None else None
    m["fcf_yield"] = _bounded("fcf_yield", fcf / mcap if fcf is not None else None, ev)
    m["earn_yield"] = _bounded("earn_yield", ni / mcap if ni is not None else None, ev)
    enterprise = mcap + debt - cash if debt is not None else None
    ebitda_ev = ebitda / enterprise if (ebitda is not None and enterprise is not None
                                        and enterprise > 0) else None
    m["ebitda_ev"] = _bounded("ebitda_ev", ebitda_ev, ev)
    if ebitda is not None and debt is not None and ebitda != 0:
        ratio = (debt - cash) / ebitda
        ev.net_debt_ebitda = ratio if math.isfinite(ratio) else None
    m["net_debt_ebitda"] = ev.net_debt_ebitda
    m["mom_12_1"] = _bounded("mom_12_1", mom.mom_12_1, ev)
    m["mom_6"] = _bounded("mom_6", mom.mom_6, ev)

    # Profit above EBITDA usually means a disposal gain. Earnings feed both the quality and the
    # value pillar, so the company is left unscored with its own reason (scoring.screen).
    ev.one_off_income = ni is not None and ebitda is not None and ni > ebitda
    if fcf is not None and ebitda is not None and fcf > config.ONE_OFF_CASH_MULTIPLE * ebitda:
        ev.flags.append("one_off_cash")
        for key in ("fcf_yield", "cash_conv"):
            m[key] = None
    ev.metrics = m
    return ev
