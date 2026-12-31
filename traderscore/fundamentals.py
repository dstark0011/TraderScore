"""PURE. Normalise Yahoo `info`, and decide which companies to refresh."""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone

from . import config
from .markets import exchange_tz
from .metrics import num

DATA_KEYS = ("name", "country", "qt", "sector", "industry", "ccy", "fccy", "mcap", "shares",
             "px", "px_date", "rev", "ebitda", "fcf", "ni", "debt", "cash", "roe", "roa", "opm")


def _text(x) -> str | None:
    if isinstance(x, str):
        x = " ".join(x.split())
        return x[:120] if x else None
    return None


def _date(text) -> date | None:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def normalise_info(ticker: str, info, now: datetime, old: dict | None = None,
                   wiki_name: str | None = None) -> dict:
    """One cache record. An `info` with neither quoteType nor marketCap is a failed fetch."""
    today = now.date()
    info = info if isinstance(info, dict) else {}
    old = old if isinstance(old, dict) else None
    if _text(info.get("quoteType")) is None and num(info.get("marketCap")) is None:
        rec = dict(old) if old else {"at": None}
        rec["fail"] = int(rec.get("fail") or 0) + 1
        rec["fail_at"] = today.isoformat()
        return rec

    px_date = None
    stamp = num(info.get("regularMarketTime"))
    if stamp is not None and stamp > 0:
        try:
            px_date = datetime.fromtimestamp(stamp, timezone.utc).astimezone(
                exchange_tz(ticker)).date()
        except (OverflowError, OSError, ValueError):
            px_date = None
    if px_date is None or px_date > today + timedelta(days=1):
        px_date = today - timedelta(days=1)

    px = num(info.get("currentPrice"))
    if px is None:
        px = num(info.get("regularMarketPrice"))
    return {
        "name": _text(info.get("longName")) or _text(info.get("shortName"))
                or _text(wiki_name) or ticker,
        "country": _text(info.get("country")),
        "qt": _text(info.get("quoteType")),
        "sector": _text(info.get("sector")),
        "industry": _text(info.get("industry")),
        "ccy": _text(info.get("currency")),
        "fccy": _text(info.get("financialCurrency")),
        "mcap": num(info.get("marketCap")),
        "shares": num(info.get("sharesOutstanding")),
        "px": px,
        "px_date": px_date.isoformat(),
        "rev": num(info.get("totalRevenue")),
        "ebitda": num(info.get("ebitda")),
        "fcf": num(info.get("freeCashflow")),
        "ni": num(info.get("netIncomeToCommon")),
        "debt": num(info.get("totalDebt")),
        "cash": num(info.get("totalCash")),
        "roe": num(info.get("returnOnEquity")),
        "roa": num(info.get("returnOnAssets")),
        "opm": num(info.get("operatingMargins")),
        "at": today.isoformat(),
        "fail": 0,
        "fail_at": None,
    }


_TEXT_KEYS = ("name", "country", "qt", "sector", "industry", "ccy", "fccy")
_NUMBER_KEYS = ("mcap", "shares", "px", "rev", "ebitda", "fcf", "ni", "debt", "cash", "roe",
                "roa", "opm")


def sanitise(rec) -> dict | None:
    """A cache record with every field of the expected type, or None if it is not a record.

    The cache is a committed file: a damaged or hand-edited entry must not be able to stop a
    run. Text fields that are not text and numbers that are not finite numbers become None,
    which the screen then reports as the ordinary missing-field reason.
    """
    if not isinstance(rec, dict):
        return None
    out = dict(rec)
    for key in _TEXT_KEYS:
        if key in out:
            out[key] = _text(out[key])
    for key in _NUMBER_KEYS:
        if key in out:
            out[key] = num(out[key])
    for key in ("at", "fail_at", "px_date"):
        if key in out and _date(out[key]) is None:
            out[key] = None
    fails = num(out.get("fail"))
    out["fail"] = int(fails) if fails is not None and fails > 0 else 0
    return out


def has_data(rec) -> bool:
    return isinstance(rec, dict) and _date(rec.get("at")) is not None


def age_days(rec: dict, now: datetime) -> int | None:
    at = _date(rec.get("at")) if isinstance(rec, dict) else None
    return (now.date() - at).days if at else None


def is_financial(rec) -> bool:
    if not has_data(rec):
        return False
    if rec.get("sector") in config.YAHOO_EXCLUDED_SECTORS:
        return True
    industry = rec.get("industry")
    industry = industry if isinstance(industry, str) else ""
    return any(industry.startswith(p) for p in config.YAHOO_EXCLUDED_INDUSTRY_PREFIXES)


def is_yahoo_excluded(rec) -> bool:
    """Yahoo has identified it as financial, real estate or not an ordinary share."""
    return has_data(rec) and (is_financial(rec) or rec.get("qt") != "EQUITY")


def _failure_blocks(rec: dict, today: date) -> bool:
    fails = int(rec.get("fail") or 0)
    failed_on = _date(rec.get("fail_at"))
    if fails <= 0 or failed_on is None:
        return False
    wait = (config.FAIL_WAIT_DAYS_REPEATED if fails >= config.FAIL_REPEATED_AFTER
            else config.FAIL_WAIT_DAYS)
    return (today - failed_on).days < wait


def refresh_queue(universe, cache: dict, now: datetime, cap: int) -> list[str]:
    """Never-fetched tickers first (in SHA-256 order), then due records, oldest first."""
    today = now.date()
    fresh: list[tuple[str, str]] = []
    due: list[tuple[str, str]] = []
    for ticker, member in universe.members.items():
        if member.pre_excluded:
            continue
        rec = cache.get(ticker)
        rec = rec if isinstance(rec, dict) else {}
        if _failure_blocks(rec, today):
            continue
        if not has_data(rec):
            fresh.append((hashlib.sha256(ticker.encode()).hexdigest(), ticker))
            continue
        limit = (config.EXCLUDED_REFRESH_DAYS if is_yahoo_excluded(rec)
                 else config.FUND_REFRESH_DAYS)
        if (today - _date(rec["at"])).days >= limit:
            due.append((rec["at"], ticker))
    queue = [t for _, t in sorted(fresh)] + [t for _, t in sorted(due)]
    return queue[:max(0, int(cap))]


def coverage(universe, cache: dict, now: datetime) -> dict:
    """Counts for status.json. coverage = with_fundamentals / (total - excluded)."""
    total = len(universe.members)
    excluded = with_fund = 0
    for ticker, member in universe.members.items():
        rec = cache.get(ticker)
        if member.pre_excluded or is_yahoo_excluded(rec):
            excluded += 1
            continue
        age = age_days(rec, now)
        if age is not None and age <= config.FUND_MAX_AGE_DAYS:
            with_fund += 1
    eligible = total - excluded
    return {"total": total, "excluded": excluded, "with_fundamentals": with_fund,
            "coverage": (with_fund / eligible) if eligible > 0 else 0.0}


def auto_cap(coverage_fraction: float) -> int:
    return (config.REFRESH_CAP_BOOTSTRAP if coverage_fraction < config.PROVISIONAL_BELOW
            else config.REFRESH_CAP_NORMAL)
