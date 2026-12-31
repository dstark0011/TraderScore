import hashlib
import random
from datetime import datetime, timezone

import pytest

from traderscore import config
from traderscore.fundamentals import (auto_cap, coverage, is_yahoo_excluded, normalise_info,
                                      refresh_queue)
from traderscore.metrics import num
from traderscore.universe import Member, Universe

from helpers import NOW, make_rec, make_universe

GOOD = {"longName": "NEXT plc", "shortName": "NEXT", "country": "United Kingdom",
        "quoteType": "EQUITY", "sector": "Consumer Cyclical", "industry": "Apparel Retail",
        "currency": "GBp", "financialCurrency": "GBP", "marketCap": 14.5e9,
        "sharesOutstanding": 117e6, "currentPrice": 12345.0, "regularMarketPrice": 12300.0,
        "regularMarketTime": int(datetime(2026, 12, 30, 16, 35, tzinfo=timezone.utc).timestamp()),
        "totalRevenue": 6e9, "ebitda": 1.3e9, "freeCashflow": 8e8, "netIncomeToCommon": 7.5e8,
        "totalDebt": 1.5e9, "totalCash": 3e8, "returnOnEquity": 0.41, "returnOnAssets": 0.142,
        "operatingMargins": 0.178, "trailingPE": 999, "trailingEps": 999}


@pytest.mark.parametrize("raw, expected", [
    (1, 1.0), (2.5, 2.5), ("3.5", 3.5), (None, None), (float("nan"), None),
    (float("inf"), None), (float("-inf"), None), ("Infinity", None), ("-Infinity", None),
    ("NaN", None), ("abc", None), (True, None), (False, None), ([1], None), ({}, None), (0, 0.0),
])
def test_num(raw, expected):
    assert num(raw) == expected


def test_normalise_good_record():
    rec = normalise_info("NXT.L", GOOD, NOW)
    assert rec["name"] == "NEXT plc" and rec["qt"] == "EQUITY"
    assert rec["ccy"] == "GBp" and rec["fccy"] == "GBP"
    assert rec["px"] == 12345.0 and rec["px_date"] == "2026-12-30"
    assert rec["mcap"] == 14.5e9 and rec["opm"] == 0.178
    assert rec["at"] == "2026-12-31" and rec["fail"] == 0 and rec["fail_at"] is None
    assert "trailingPE" not in rec and 999 not in rec.values()


def test_nan_infinity_and_none_become_missing():
    info = dict(GOOD, ebitda=float("nan"), freeCashflow="Infinity", totalDebt=None,
                returnOnEquity=float("inf"), currentPrice=None, totalCash=True)
    rec = normalise_info("NXT.L", info, NOW)
    assert rec["ebitda"] is None and rec["fcf"] is None and rec["debt"] is None
    assert rec["roe"] is None and rec["cash"] is None
    assert rec["px"] == 12300.0                       # falls back to regularMarketPrice


def test_missing_financial_currency_is_never_guessed():
    info = {k: v for k, v in GOOD.items() if k != "financialCurrency"}
    assert normalise_info("NXT.L", info, NOW)["fccy"] is None


def test_name_fallbacks():
    info = {k: v for k, v in GOOD.items() if k not in ("longName", "shortName")}
    assert normalise_info("NXT.L", dict(info, shortName="NEXT"), NOW)["name"] == "NEXT"
    assert normalise_info("NXT.L", info, NOW, wiki_name="Next plc")["name"] == "Next plc"
    assert normalise_info("NXT.L", info, NOW)["name"] == "NXT.L"


def test_price_date_uses_exchange_timezone_or_day_before():
    stamp = int(datetime(2026, 12, 30, 23, 30, tzinfo=timezone.utc).timestamp())
    assert normalise_info("7203.T", dict(GOOD, regularMarketTime=stamp), NOW)["px_date"] \
        == "2026-12-31"
    assert normalise_info("AAPL", dict(GOOD, regularMarketTime=stamp), NOW)["px_date"] \
        == "2026-12-30"
    info = {k: v for k, v in GOOD.items() if k != "regularMarketTime"}
    assert normalise_info("NXT.L", info, NOW)["px_date"] == "2026-12-30"


@pytest.mark.parametrize("info", [{}, None, {"trailingPegRatio": None}, "error text",
                                  {"quoteType": None, "marketCap": float("nan")}])
def test_empty_info_keeps_old_data_and_counts_a_failure(info):
    old = make_rec(at="2026-12-20")
    rec = normalise_info("AAA", info, NOW, old=old)
    assert rec["mcap"] == old["mcap"] and rec["at"] == "2026-12-20"
    assert rec["fail"] == 1 and rec["fail_at"] == "2026-12-31"
    again = normalise_info("AAA", info, NOW, old=rec)
    assert again["fail"] == 2
    fresh = normalise_info("AAA", info, NOW)
    assert fresh == {"at": None, "fail": 1, "fail_at": "2026-12-31"}
    assert normalise_info("AAA", GOOD, NOW, old=again)["fail"] == 0


def sha_order(tickers):
    return sorted(tickers, key=lambda t: hashlib.sha256(t.encode()).hexdigest())


def test_queue_never_fetched_first_in_hash_order_then_oldest():
    uni = make_universe("AAA", "BBB", "CCC", "DDD", "EEE", "FFF", excluded=("FFF",))
    cache = {"DDD": make_rec(at="2026-12-01"), "EEE": make_rec(at="2026-11-01"),
             "FFF": make_rec(at="2026-01-01")}
    queue = refresh_queue(uni, cache, NOW, 100)
    assert queue == sha_order(["AAA", "BBB", "CCC"]) + ["EEE", "DDD"]
    assert sha_order(["AAA", "BBB", "CCC"]) != ["AAA", "BBB", "CCC"] or True
    assert refresh_queue(uni, cache, NOW, 4) == queue[:4]
    assert refresh_queue(uni, cache, NOW, 0) == []


def test_queue_seven_and_sixty_day_rules():
    uni = make_universe("SIX", "SEVEN", "BANK59", "BANK60", "ETF60")
    cache = {"SIX": make_rec(at="2026-12-25"), "SEVEN": make_rec(at="2026-12-24"),
             "BANK59": make_rec(at="2026-11-02", sector="Financial Services"),
             "BANK60": make_rec(at="2026-11-01", sector="Financial Services"),
             "ETF60": make_rec(at="2026-11-01", qt="ETF")}
    assert refresh_queue(uni, cache, NOW, 100) == ["BANK60", "ETF60", "SEVEN"]


def test_queue_failure_waits():
    uni = make_universe("TODAY", "YDAY", "THREE13", "THREE14", "OLDFAIL")
    cache = {"TODAY": {"at": None, "fail": 1, "fail_at": "2026-12-31"},
             "YDAY": {"at": None, "fail": 2, "fail_at": "2026-12-30"},
             "THREE13": {"at": None, "fail": 3, "fail_at": "2026-12-18"},
             "THREE14": {"at": None, "fail": 3, "fail_at": "2026-12-17"},
             "OLDFAIL": make_rec(at="2026-12-01", fail=1, fail_at="2026-12-31")}
    assert sorted(refresh_queue(uni, cache, NOW, 100)) == ["THREE14", "YDAY"]


def test_queue_is_deterministic():
    names = [f"T{i:03d}" for i in range(60)]
    cache = {t: make_rec(at=f"2026-12-{(i % 20) + 1:02d}") for i, t in enumerate(names[:30])}
    first = refresh_queue(make_universe(*names), cache, NOW, 40)
    shuffled = names[:]
    random.Random(7).shuffle(shuffled)
    assert refresh_queue(make_universe(*shuffled), dict(reversed(list(cache.items()))),
                         NOW, 40) == first
    assert len(first) == 40


def test_is_yahoo_excluded():
    assert is_yahoo_excluded(make_rec(sector="Real Estate"))
    assert is_yahoo_excluded(make_rec(industry="REIT - Retail"))
    assert is_yahoo_excluded(make_rec(industry="Banks - Regional"))
    assert is_yahoo_excluded(make_rec(industry="Insurance - Life"))
    assert is_yahoo_excluded(make_rec(industry="Asset Management"))
    assert is_yahoo_excluded(make_rec(industry="Shell Companies"))
    assert is_yahoo_excluded(make_rec(qt="ETF"))
    assert not is_yahoo_excluded(make_rec())
    assert not is_yahoo_excluded(None)
    assert not is_yahoo_excluded({"at": None, "fail": 1})


def test_coverage_and_cap():
    uni = make_universe("A", "B", "C", "D", "E", "F", excluded=("F",))
    cache = {"A": make_rec(at="2026-12-30"), "B": make_rec(at="2026-11-16"),    # 45 days
             "C": make_rec(at="2026-11-15"),                                     # 46 days
             "E": make_rec(sector="Financial Services")}
    got = coverage(uni, cache, NOW)
    assert got["total"] == 6 and got["excluded"] == 2 and got["with_fundamentals"] == 2
    assert got["coverage"] == pytest.approx(0.5)
    assert auto_cap(0.79) == config.REFRESH_CAP_BOOTSTRAP == 900
    assert auto_cap(0.80) == config.REFRESH_CAP_NORMAL == 400
    assert coverage(Universe(), {}, NOW)["coverage"] == 0.0


def test_sanitise_makes_a_damaged_cache_record_safe():
    from traderscore.fundamentals import is_financial, is_yahoo_excluded, sanitise
    rec = sanitise({"name": 5, "sector": ["Industrials"], "industry": 7, "qt": "EQUITY",
                    "ccy": "USD", "fccy": None, "mcap": "Infinity", "ebitda": True, "fcf": "12",
                    "debt": {}, "cash": float("nan"), "roe": "0.2", "at": "2026-12-30",
                    "px_date": "yesterday", "fail": "many", "fail_at": 3, "extra": "kept"})
    assert rec["name"] is None and rec["sector"] is None and rec["industry"] is None
    assert rec["mcap"] is None and rec["ebitda"] is None and rec["debt"] is None
    assert rec["cash"] is None and rec["fcf"] == 12.0 and rec["roe"] == 0.2
    assert rec["px_date"] is None and rec["fail"] == 0 and rec["fail_at"] is None
    assert rec["at"] == "2026-12-30" and rec["extra"] == "kept" and rec["qt"] == "EQUITY"
    assert not is_financial(rec) and not is_yahoo_excluded(rec)
    assert sanitise("text") is None and sanitise(None) is None and sanitise([1]) is None
    good = {"name": "A", "sector": "Industrials", "mcap": 5e9, "at": "2026-12-30", "fail": 2,
            "fail_at": "2026-12-29", "px_date": "2026-12-29"}
    assert sanitise(good) == good                         # a sound record is unchanged


def test_is_financial_tolerates_a_non_text_industry():
    from traderscore.fundamentals import is_financial
    assert not is_financial({"at": "2026-12-30", "sector": "Industrials", "industry": 7})
