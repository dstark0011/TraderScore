"""PURE. Filters, percentiles, pillars and ranking."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from . import config
from .fundamentals import age_days, has_data, is_financial
from .metrics import Evaluation, num

log = logging.getLogger(__name__)

QUALITY = ("returns", "op_margin", "cash_conv")
VALUE = ("fcf_yield", "earn_yield", "ebitda_ev")
EXCLUDED_REASONS = ("excluded_financial", "not_equity")

_REQUIRED = (            # (record key, reason) in the order of the table in DESIGN.md 2.7
    ("sector", "no_sector"),
    ("ccy", "no_currency"),
    ("fccy", "no_currency"),
    ("mcap", "no_market_cap"),
    ("ebitda", "no_ebitda"),
    ("fcf", "no_fcf"),
    ("debt", "no_debt_figure"),
)
_NUMERIC = {"mcap", "ebitda", "fcf", "debt"}
DATA_ERROR = "data_error"            # an unexpected exception while working on one company


@dataclass
class Candidate:
    ticker: str
    name: str
    region: str
    pre_excluded: bool = False
    rec: dict | None = None
    ev: Evaluation | None = None
    error: str | None = None         # set by the caller when this company's data broke the code
    # filled in by rank_all
    flags: list = field(default_factory=list)
    pillars: dict = field(default_factory=dict)
    raw_score: float = 0.0
    score: float = 0.0
    peer_group: str = "all"
    rank: int = 0


def pre_screen(c: Candidate, now: datetime) -> str | None:
    """Steps 1-4 of the screen that need no prices: exclusions and missing fields."""
    rec = c.rec
    if c.pre_excluded or is_financial(rec):
        return "excluded_financial"
    if has_data(rec) and rec.get("qt") != "EQUITY":
        return "not_equity"
    if c.error:
        return c.error
    if not has_data(rec):
        return "no_fundamentals"
    if age_days(rec, now) > config.FUND_MAX_AGE_DAYS:
        return "old_fundamentals"
    for key, reason in _REQUIRED:
        if key in _NUMERIC:
            value = num(rec.get(key))
            if value is None or (key == "mcap" and value <= 0):
                return reason            # a market cap of zero or less is no market cap
        elif not isinstance(rec.get(key), str) or not rec[key].strip():
            return reason
    return None


def screen(c: Candidate, now: datetime) -> str | None:
    """First failure wins. Returns None for a company that passes steps 1-7."""
    reason = pre_screen(c, now)
    if reason:
        return reason
    ev = c.ev
    if ev is None:
        return "stale_price"
    if ev.reason:        # no_fx, stale_price, price_jump, unit_mismatch, price_glitch
        return ev.reason
    if ev.mcap_gbp is None or ev.mcap_gbp <= 0:
        return "no_market_cap"
    if ev.ebitda_gbp is None:
        return "no_ebitda"
    if ev.fcf_gbp is None:
        return "no_fcf"
    if ev.mcap_gbp > config.MAX_MCAP_GBP:
        return "suspect_data"
    if ev.rev_gbp is not None and ev.ebitda_gbp > ev.rev_gbp:
        return "suspect_data"
    if ev.out_of_range >= config.SUSPECT_OUT_OF_RANGE:
        return "suspect_data"
    if ev.mcap_gbp < config.MIN_MCAP_GBP:
        return "small_cap"
    if ev.ebitda_gbp <= 0:
        return "negative_ebitda"
    if ev.fcf_gbp <= 0:
        return "negative_fcf"
    if ev.net_debt_ebitda is None or ev.net_debt_ebitda >= config.MAX_NET_DEBT_EBITDA:
        return "high_debt"
    if ev.one_off_income:
        return "one_off_income"
    return None


def _available(c: Candidate) -> dict:
    m = c.ev.metrics
    return {
        "returns": m.get("roe") is not None or m.get("roa") is not None,
        "op_margin": m.get("op_margin") is not None,
        "cash_conv": m.get("cash_conv") is not None,
        "fcf_yield": m.get("fcf_yield") is not None,
        "earn_yield": m.get("earn_yield") is not None,
        "ebitda_ev": m.get("ebitda_ev") is not None,
    }


def missing_components(c: Candidate) -> list[str] | None:
    """Names of the (at most one per pillar) missing components, or None if too much is missing."""
    have = _available(c)
    m = c.ev.metrics
    if m.get("mom_12_1") is None or m.get("mom_6") is None:
        return None
    missing = []
    for group in (QUALITY, VALUE):
        absent = [name for name in group if not have[name]]
        if len(absent) > 1:
            return None
        missing += absent
    return missing


_TRAILING = {"plc", "inc", "corp", "corporation", "company", "co", "ltd", "limited", "ag", "sa",
             "se", "nv", "spa", "ab", "asa", "oyj", "as", "holdings", "group"}


def normalise_name(name: str) -> str:
    text = (name or "").lower()
    text = re.sub(r"\bclass [abc]\b", " ", text)
    text = re.sub(r"[^\w\s]|_", "", text)
    words = text.split()
    while len(words) > 1 and words[-1] in _TRAILING:
        words.pop()
    return " ".join(words)


def percentile(value: float, values: list[float]) -> float:
    """100 x (lower + 0.5 x (equal - 1)) / (n - 1); 50 when n is 1. `values` includes `value`."""
    n = len(values)
    if n <= 1:
        return 50.0
    lower = sum(1 for v in values if v < value)
    equal = sum(1 for v in values if v == value)
    return 100.0 * (lower + 0.5 * (equal - 1)) / (n - 1)


def total_score(quality: float, value: float, momentum: float) -> float:
    return (config.W_QUALITY * quality + config.W_VALUE * value
            + config.W_MOMENTUM * momentum)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def rank_all(candidates: list[Candidate], now: datetime):
    """Returns (ranked candidates, {ticker: reason not scored})."""
    unscored: dict[str, str] = {}
    passing: list[Candidate] = []
    for c in sorted(candidates, key=lambda c: c.ticker):
        try:
            reason = screen(c, now)
            if reason is None:
                missing = missing_components(c)
                if missing is None:
                    reason = "insufficient_data"
                else:
                    c.flags = list(c.ev.flags) + [f"missing:{name}" for name in missing]
        except Exception as exc:               # noqa: BLE001 - one company must not stop the run
            log.warning("%s: left unscored after an unexpected error: %r", c.ticker, exc)
            reason = DATA_ERROR
        if reason:
            unscored[c.ticker] = reason
        else:
            passing.append(c)

    # Step 5 (before percentiles): one line per company.
    groups: dict[tuple, list[Candidate]] = {}
    for c in passing:
        groups.setdefault((normalise_name(c.name), c.rec.get("sector")), []).append(c)
    kept: list[Candidate] = []
    for members in groups.values():
        members.sort(key=lambda c: (sum(f.startswith("missing:") for f in c.flags),
                                    config.REGIONS.index(c.region)
                                    if c.region in config.REGIONS else len(config.REGIONS),
                                    c.ticker))
        kept.append(members[0])
        for dropped in members[1:]:
            unscored[dropped.ticker] = "duplicate_listing"
    kept.sort(key=lambda c: c.ticker)

    # Step 2: percentiles within the sector when it has enough values, else among everyone.
    pct: dict[str, dict[str, float]] = {c.ticker: {} for c in kept}
    used_sector: dict[str, list[bool]] = {c.ticker: [] for c in kept}
    for metric in config.RANKED_METRICS:
        everyone = [c.ev.metrics[metric] for c in kept if c.ev.metrics.get(metric) is not None]
        by_sector: dict[str, list[float]] = {}
        for c in kept:
            value = c.ev.metrics.get(metric)
            if value is not None:
                by_sector.setdefault(c.rec["sector"], []).append(value)
        for c in kept:
            value = c.ev.metrics.get(metric)
            if value is None:
                continue
            peers = by_sector[c.rec["sector"]]
            sector_ok = len(peers) >= config.MIN_SECTOR_GROUP
            pct[c.ticker][metric] = percentile(value, peers if sector_ok else everyone)
            used_sector[c.ticker].append(sector_ok)

    # Steps 3 and 4.
    for c in kept:
        p = pct[c.ticker]
        returns = [p[k] for k in ("roe", "roa") if k in p]
        quality = [_mean(returns) if returns else config.NEUTRAL,
                   p.get("op_margin", config.NEUTRAL), p.get("cash_conv", config.NEUTRAL)]
        value = [p.get(k, config.NEUTRAL) for k in VALUE]
        q, v, m = _mean(quality), _mean(value), _mean([p["mom_12_1"], p["mom_6"]])
        c.raw_score = total_score(q, v, m)
        c.score = round(c.raw_score, 1)
        c.pillars = {"quality": round(q, 1), "value": round(v, 1), "momentum": round(m, 1)}
        flags = used_sector[c.ticker]
        c.peer_group = "sector" if flags and 2 * sum(flags) >= len(flags) else "all"

    # Step 6.
    kept.sort(key=lambda c: (-c.raw_score, -c.ev.mcap_gbp, c.ticker))
    for i, c in enumerate(kept, start=1):
        c.rank = i
    return kept, unscored
