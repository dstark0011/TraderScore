"""Shared builders and fake network clients for the tests."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from traderscore.fx import Rates
from traderscore.markets import PriceFrame, Quote
from traderscore.metrics import Evaluation
from traderscore.net_yahoo import RateLimited
from traderscore.scoring import Candidate
from traderscore.universe import Member, Universe

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 31, 5, 40, tzinfo=timezone.utc)       # the scheduled run time
LATE = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc)      # after every close


def utc(y, m, d, hh=12, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def weekdays(start: date, end: date):
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def flat(start: date, end: date, value=100.0, special: dict | None = None) -> list:
    special = special or {}
    return [(d, special.get(d, value)) for d in weekdays(start, end)]


def rates(**extra) -> Rates:
    table = {"GBP": 1.0, "USD": 0.8, "EUR": 0.85, "HKD": 0.1, "CNY": 0.11, "JPY": 0.005}
    table.update(extra)
    return Rates(table, {c: "2026-12-30" for c in table if c != "GBP"})


def make_rec(**over) -> dict:
    rec = {"name": "Example Corp", "country": "United States", "qt": "EQUITY",
           "sector": "Industrials", "industry": "Machinery", "ccy": "USD", "fccy": "USD",
           "mcap": 10e9, "shares": 100e6, "px": 100.0, "px_date": "2026-12-30",
           "rev": 5e9, "ebitda": 1e9, "fcf": 5e8, "ni": 4e8, "debt": 1e9, "cash": 5e8,
           "roe": 0.2, "roa": 0.1, "opm": 0.15, "at": "2026-12-28", "fail": 0, "fail_at": None}
    rec.update(over)
    return rec


def make_ev(**over) -> Evaluation:
    ev = Evaluation(metrics={"roe": 0.2, "roa": 0.1, "op_margin": 0.15, "cash_conv": 1.2,
                             "fcf_yield": 0.05, "earn_yield": 0.04, "ebitda_ev": 0.09,
                             "net_debt_ebitda": 0.5, "mom_12_1": 0.1, "mom_6": 0.05},
                    mcap_gbp=8e9, ebitda_gbp=8e8, fcf_gbp=4e8, rev_gbp=4e9,
                    net_debt_ebitda=0.5, price=100.0, price_date="2026-12-30")
    metrics = over.pop("metrics", {})
    for key, value in over.items():
        setattr(ev, key, value)
    ev.metrics.update(metrics)
    return ev


def make_candidate(ticker="AAA", name=None, region="US", rec=None, ev=None, pre_excluded=False,
                   **rec_over) -> Candidate:
    record = make_rec(**rec_over) if rec is None else rec
    return Candidate(ticker, name or f"{ticker} Corp", region, pre_excluded, record,
                     make_ev() if ev is None else ev)


def make_universe(*tickers, excluded=()) -> Universe:
    uni = Universe()
    for t in tickers:
        uni.members[t] = Member(t, f"{t} name", "US", ["sp500"], [], t in excluded)
    return uni


# ------------------------------------------------------------------------------- fakes

class FakeYahoo:
    """Stands in for YahooClient. Everything is in memory."""

    def __init__(self, frames=None, infos=None, fx=None, quotes=None, limit_after=None):
        self.frames = frames or {}
        self.infos = infos or {}
        self.fx = fx if fx is not None else {"USD": (1.25, date(2026, 12, 30))}
        self.quotes = quotes or {}
        self.limit_after = limit_after
        self.info_calls: list[str] = []
        self.quote_calls: list[str] = []

    def fetch_fx(self, currencies):
        return {c: q for c, q in self.fx.items() if c in set(currencies)}

    def fetch_prices(self, tickers, start):
        return {t: self.frames[t] for t in tickers if t in self.frames}

    def fetch_info(self, ticker):
        if self.limit_after is not None and len(self.info_calls) >= self.limit_after:
            raise RateLimited(ticker)
        self.info_calls.append(ticker)
        return self.infos.get(ticker, {})

    def fetch_quote(self, ticker, start):
        self.quote_calls.append(ticker)
        return self.quotes.get(ticker)


class FakeGitHub:
    def __init__(self, issues=None):
        self.issues = issues or []
        self.comments: list[tuple[int, str]] = []
        self.closed: list[tuple[int, str]] = []
        self.fail_replies = False

    def list_open_issues(self, creator):
        return [i for i in self.issues if i["number"] not in {n for n, _ in self.closed}]

    def comment(self, number, text):
        if self.fail_replies:
            raise RuntimeError("reply failed")
        self.comments.append((number, text))

    def close(self, number, reason):
        if self.fail_replies:
            raise RuntimeError("reply failed")
        self.closed.append((number, reason))


def issue(number, title, login="dstark0011", comments=0, pull_request=False) -> dict:
    out = {"number": number, "title": title, "user": {"login": login}, "comments": comments,
           "body": "IGNORED BODY @someone"}
    if pull_request:
        out["pull_request"] = {"url": "x"}
    return out


def usd_quote(price=200.0, day=date(2026, 12, 30), splits=None, extra_bars=()) -> Quote:
    bars = [(day - timedelta(days=1), price), (day, price)] + list(extra_bars)
    return Quote("USD", sorted(bars), list(splits or []))
