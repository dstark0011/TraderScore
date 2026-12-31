"""Independent tester: tests named test_defect_* fail while the defect is present."""
import random
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from traderscore import commands, pipeline, portfolio, scoring
from traderscore.fx import Rates
from traderscore.markets import PriceFrame, Quote
from traderscore.metrics import evaluate
from traderscore.parsers import PARSERS
from traderscore.tickers import to_yahoo

from helpers import (LATE, NOW, FakeGitHub, FakeYahoo, flat, issue, make_candidate, make_ev,
                     make_rec, rates, usd_quote, utc)

ROOT = Path(__file__).resolve().parent.parent
START, END = date(2025, 11, 14), date(2026, 12, 31)


def frame(value=100.0):
    s = flat(START, END, value)
    return PriceFrame(close=list(s), adj_close=list(s))


# ---------------------------------------------------------------- defects

def test_defect_zero_market_cap_does_not_crash():
    ev = evaluate(make_rec(mcap=0), frame(), rates(), "AAA", LATE)
    assert ev is not None


def test_defect_zero_market_cap_does_not_stop_the_score_run(tmp_path):
    page = ("<table><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>"
            + "".join(f"<tr><td>T{i:03d}</td><td>Co {i}</td><td>Industrials</td></tr>"
                      for i in range(500)) + "</table>")

    def fetch(index):
        if index == "sp500":
            return page
        raise RuntimeError("x")
    y = FakeYahoo(frames={"T000": frame()},
                  infos={"T000": {"quoteType": "EQUITY", "marketCap": 0, "sector": "Industrials",
                                  "currency": "USD", "financialCurrency": "USD",
                                  "ebitda": 1e9, "freeCashflow": 5e8, "totalDebt": 1e9}})
    pipeline.run_score(tmp_path, fetch, y, LATE, max_refresh=2000)


def test_defect_suite_still_passes_after_first_published_run(tmp_path):
    copy = tmp_path / "repo"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "test_tester*"))
    (copy / "data").mkdir(exist_ok=True)
    (copy / "data" / "fx.json").write_text("{}")
    (copy / "docs" / "data").mkdir(exist_ok=True)
    (copy / "docs" / "data" / "latest.json").write_text("{}")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "tests/test_policy.py"], cwd=copy, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-600:]


def test_defect_untrack_after_long_gap_applies_the_split():
    """Position last valued 3 Aug; 2:1 split 7 Sep; daily job down; untrack on 31 Dec."""
    pf = portfolio.empty()
    portfolio.open_position(pf, "T001", "X", usd_quote(200.0, date(2026, 8, 3)),
                            rates(), utc(2026, 8, 4), 1)

    class Y(FakeYahoo):
        def fetch_quote(self, ticker, start):      # like Yahoo: only rows from `start`
            days = [(d, 100.0) for d, _ in flat(START, date(2026, 12, 30))]
            return Quote("USD", [b for b in days if b[0] >= start],
                         [s for s in [(date(2026, 9, 7), 2.0)] if s[0] >= start])

    import tempfile
    from traderscore import store
    root = Path(tempfile.mkdtemp())
    store.save(root / "docs/data/portfolio.json", portfolio.finish(pf, utc(2026, 8, 4)))
    pipeline.run_portfolio(root, Y(), FakeGitHub([issue(2, "untrack T001")]), NOW,
                           "dstark0011", only_sweep=True)
    closed = store.load(root / "docs/data/portfolio.json", None)["closed"][0]
    assert closed["proceeds_gbp"] == pytest.approx(500.0)


def test_defect_price_and_currency_effects_sum_to_profit():
    rng = random.Random(1)
    bad = []
    for _ in range(3000):
        pos = {"cost_gbp": 500.0, "entry_price": 100.0}
        price, fx = rng.uniform(60, 160), rng.uniform(0.7, 0.9)
        value = 500 / (100 * 0.8) * price * fx
        e = portfolio._effects(pos, price, value)
        if round(e["price_effect_gbp"] + e["fx_effect_gbp"], 2) != e["pnl_gbp"]:
            bad.append((price, fx, e))
    assert not bad, f"{len(bad)}/3000 differ by 1p, e.g. {bad[0]}"


def test_defect_one_off_income_company_is_left_out_with_its_own_reason():
    """Was `..._can_still_be_scored`. Decision A: such a company stays unscored (its earnings
    feed two pillars), but the reason is now `one_off_income`, not `insufficient_data`."""
    ev = evaluate(make_rec(ni=1.2e9, ebitda=1e9), frame(), rates(), "AAA", LATE)
    ranked, unscored = scoring.rank_all([make_candidate("AAA", ev=ev)], LATE)
    assert ranked == [] and unscored == {"AAA": "one_off_income"}


def test_defect_price_glitch_company_is_left_out_with_its_own_reason():
    series = flat(START, END, 100.0, {date(2026, 8, 3): 400.0})
    ev = evaluate(make_rec(), PriceFrame(close=flat(START, END), adj_close=series), rates(),
                  "AAA", LATE)
    ranked, unscored = scoring.rank_all([make_candidate("AAA", ev=ev)], LATE)
    assert ranked == [] and unscored == {"AAA": "price_glitch"}


# ---------------------------------------------------------------- checks of sound areas

@pytest.mark.parametrize("title", [
    "track", "track ../..", "track A\u200bAPL", "track \uff21APL", "track AAPL\r\nx",
    '{"a":"track AAPL"}', "track: AAPL", "track 'AAPL'", "track AAPL && id", "x" * 100000,
    "track " + "A" * 100000,
])
def test_hostile_titles_rejected(title):
    assert commands.parse_title(title) is None


@pytest.mark.parametrize("raw,ex,want", [
    ("BRK.B", "", "BRK-B"), ("BT.A", ".L", "BT-A.L"), ("SEHK: 5", ".HK", "0005.HK"),
    ("SGX: D05", ".SI", "D05.SI"), ("TYO: 543A", ".T", "543A.T"), ("NOVO B", ".CO", "NOVO-B.CO"),
])
def test_mapping(raw, ex, want):
    assert to_yahoo(raw, ex) == want


def table(headers, row):
    return ("<table><tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr><tr>"
            + "".join(f"<td>{c}</td>" for c in row) + "</tr></table>")


@pytest.mark.parametrize("index,headers,row,want", [
    ("sp500", ["Symbol", "Security", "GICS Sector", "GICS Sub-Industry"],
     ["BRK.B", "Berkshire", "Financials", "x"], "BRK-B"),
    ("ftse100", ["Company", "Ticker", "ISIN", "FTSE industry classification benchmark sector"],
     ["BT", "BT.A", "GB1", "Telecoms"], "BT-A.L"),
    ("ftse250", ["Company", "Ticker", "FTSE Industry Classification Benchmark sector"],
     ["Greggs", "GRG", "Food"], "GRG.L"),
    ("stoxx600", ["Company", "Ticker", "ISIN", "Main listing", "Country", "Supersector"],
     ["LVMH", "MC", "FR1", "Euronext", "France", "Consumer"], "MC.PA"),
    ("hsi", ["Ticker", "Name", "Sub-index"], ["SEHK: 5", "HSBC", "Finance"], "0005.HK"),
    ("sti", ["Stock symbol", "Company"], ["SGX: D05", "DBS"], "D05.SI"),
    ("asx200", ["Code", "Company", "Sector", "Market Capitalisation (A$)", "Headquarters"],
     ["BHP", "BHP Group", "Materials", "1", "Melbourne"], "BHP.AX"),
])
def test_verified_live_headers(index, headers, row, want):
    got = PARSERS[index](table(headers, row))
    assert [c.ticker for c in got] == [want]
    assert got[0].name == row[headers.index(next(h for h in headers if h in ("Security", "Company", "Name")))]


def test_nikkei_verified_bullet_format():
    got = PARSERS["nikkei225"]("<ul><li><a>ANA Holdings</a> ( <a>TYO</a>: <a>9202</a>)</li></ul>")
    assert [(c.ticker, c.name) for c in got] == [("9202.T", "ANA Holdings")]


def test_scores_stay_in_range_and_order_is_stable():
    rng = random.Random(7)
    for _ in range(100):
        cands = []
        for i in range(rng.randint(1, 45)):
            m = {k: rng.choice([0.0, 0.1, 0.1, -0.2, 1.0, rng.random()])
                 for k in ("roe", "roa", "op_margin", "cash_conv", "fcf_yield", "earn_yield",
                           "ebitda_ev", "mom_12_1", "mom_6")}
            cands.append(make_candidate(f"T{i:02d}", name=f"N{i} x", sector=rng.choice("AB"),
                                        ev=make_ev(metrics=m)))
        a, _ = scoring.rank_all(cands, LATE)
        assert all(0 <= c.score <= 100 for c in a)
        rng.shuffle(cands)
        b, _ = scoring.rank_all(cands, LATE)
        assert [c.ticker for c in a] == [c.ticker for c in b]


def test_accounting_identity_over_many_days_no_drift():
    pf = portfolio.empty()
    pos = portfolio.open_position(pf, "A", "A", usd_quote(100.0, date(2026, 1, 5)), rates(),
                                  utc(2026, 1, 6), 1)
    day, price, rng = date(2026, 1, 6), 100.0, random.Random(2)
    for _ in range(300):
        day += timedelta(days=1)
        price *= rng.uniform(0.97, 1.031)
        portfolio.revalue(pos, usd_quote(price, day), rates(), utc(day.year, day.month, day.day, 23))
    assert pos["value_gbp"] == pytest.approx(round(5.0 * pos["price"], 2))


def test_defect_missing_usd_rate_is_not_published_as_a_healthy_run(tmp_path, monkeypatch):
    """One major FX rate unavailable: every company in that currency drops out silently."""
    import test_pipeline as P
    from traderscore import config, store

    # One index only, so that the missing-index rule (decision D) cannot be what trips this.
    monkeypatch.setattr(config, "INDICES", {"sp500": config.INDICES["sp500"]})

    def inf(i):
        d = P.info_for(i)
        if i % 2:
            d.update(currency="EUR", financialCurrency="EUR")
        return d
    y = P.yahoo(infos={t: inf(i) for i, t in enumerate(P.TICKERS)},
                fx={"EUR": (1.17, date(2026, 12, 30))})
    status = pipeline.run_score(tmp_path, P.fetch_page, y, NOW)
    assert not (status["ok"] and status["message"] is None), status["unscored"]
    affected = status["unscored"]["no_fx"]
    assert affected >= 20 and "USD" in status["message"] and str(affected) in status["message"]
    latest = store.load(tmp_path / "docs/data/latest.json", None)
    assert latest["provisional"] is True
    assert store.load(tmp_path / "docs/data/history/2026-12-31.json", None)["provisional"] is True


def _sweep(root, issues, now=NOW):
    y = FakeYahoo(quotes={"T001": usd_quote(100.0, date(2026, 12, 30))})
    return pipeline.run_portfolio(root, y, FakeGitHub(issues), now, "dstark0011", only_sweep=True)


def test_defect_unanswered_duplicate_issue_does_not_later_open_a_position(tmp_path):
    from traderscore import store
    store.save(tmp_path / "data/universe.json", {"indices": {"sp500": {"fetched": "2026-12-30",
               "members": [{"ticker": "T001", "name": "X", "wiki_sector": None}]}}})
    _sweep(tmp_path, [issue(1, "track T001")])
    dup = issue(2, "track T001")
    _sweep(tmp_path, [dup])                        # answered "duplicate", but the reply fails
    _sweep(tmp_path, [issue(3, "untrack T001")])
    _sweep(tmp_path, [dup])                        # still open on GitHub at the next sweep
    assert store.load(tmp_path / "docs/data/portfolio.json", None)["open"] == []
