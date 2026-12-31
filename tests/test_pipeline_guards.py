"""Regression tests for the faults an independent tester found in the score run.

Each test names the behaviour it protects. Fakes only; nothing here uses the network.
"""
from datetime import date, timedelta

import pytest

from traderscore import config, metrics, pipeline, store

import test_pipeline as P
from helpers import NOW, make_universe, rates


@pytest.fixture
def sp500_only(monkeypatch):
    monkeypatch.setattr(config, "INDICES", {"sp500": config.INDICES["sp500"]})


def docs(root):
    return root / "docs" / "data"


# ------------------------------------------------- one bad company cannot stop the score run

def test_unusable_market_caps_are_unscored_and_the_run_is_published(tmp_path, sp500_only):
    bad = {"T001": 0, "T002": -4e9, "T004": float("inf"), "T007": "abc"}
    infos = {t: P.info_for(i) for i, t in enumerate(P.TICKERS)}
    for ticker, value in bad.items():
        infos[ticker]["marketCap"] = value
    status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(infos=infos), NOW)
    assert status["ok"] is True and status["message"] is None
    assert status["unscored"]["no_market_cap"] == len(bad)
    tickers = {row[1] for row in P.read(docs(tmp_path) / "scores.json")["rows"]}
    assert not tickers & set(bad)


def test_a_zero_market_cap_already_in_the_committed_cache_does_not_crash_later_runs(
        tmp_path, sp500_only):
    """The cache is committed before scoring, so a bad record is met again for up to 7 days."""
    pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(), NOW)
    cache = P.read(tmp_path / "data" / "fundamentals.json")
    cache["T001"]["mcap"] = 0
    cache["T002"].update(sector=["Industrials"], industry=7, name=None, ccy=5, fail="many")
    cache["T004"].update(ebitda="Infinity", fcf=True, debt={}, px_date="yesterday")
    cache["T007"] = "not a record"
    store.save_lines(tmp_path / "data" / "fundamentals.json", cache)
    client = P.yahoo()
    status = pipeline.run_score(tmp_path, P.fetch_page, client, NOW + timedelta(days=1))
    assert status["ok"] is True
    assert client.info_calls == ["T007"]                 # only the unreadable record is refetched
    assert status["unscored"]["no_market_cap"] == 1
    P.check_latest(P.read(docs(tmp_path) / "latest.json"))


def test_an_unexpected_exception_for_one_company_is_counted_not_fatal(tmp_path, sp500_only,
                                                                       monkeypatch, caplog):
    real = metrics.evaluate

    def flaky(rec, frame, fx, ticker, now):
        if ticker in ("T001", "T002"):
            raise ZeroDivisionError("float division by zero")
        return real(rec, frame, fx, ticker, now)

    monkeypatch.setattr(pipeline, "evaluate", flaky)
    with caplog.at_level("WARNING"):
        status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(), NOW)
    assert status["ok"] is True
    assert status["unscored"]["data_error"] == 2
    assert "T001" in caplog.text and "ZeroDivisionError" in caplog.text
    scores = P.read(docs(tmp_path) / "scores.json")
    assert not {"T001", "T002"} & {row[1] for row in scores["rows"]}
    counted = sum(status["unscored"].values()) + status["universe"]["scored"] \
        + status["universe"]["excluded"]
    assert counted == 500


# ----------------------------------------------------------- a missing major exchange rate

def eur_for(share):
    """Infos in which every `share`-th company quotes and reports in EUR."""
    infos = {}
    for i, ticker in enumerate(P.TICKERS):
        infos[ticker] = P.info_for(i)
        if i % share == 1:
            infos[ticker].update(currency="EUR", financialCurrency="EUR")
    return infos


def test_missing_rate_for_many_companies_makes_the_run_provisional(tmp_path, sp500_only):
    both = {"USD": (1.25, date(2026, 12, 30)), "EUR": (1.17, date(2026, 12, 30))}
    early = {c: (r, date(2026, 12, 21)) for c, (r, _) in both.items()}
    client = P.yahoo(infos=eur_for(4), fx=early)
    first = pipeline.run_score(tmp_path, P.fetch_page, client, NOW - timedelta(days=9))
    assert first["ok"] and first["message"] is None

    # Day two: no EUR rate, and the saved one is too old to use. A quarter of companies go.
    usd_only = {"USD": (1.25, date(2026, 12, 30))}
    status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(infos=eur_for(4), fx=usd_only),
                                NOW)
    affected = status["unscored"]["no_fx"]
    assert affected >= config.FX_GAP_MIN_COMPANIES
    assert status["ok"] is True
    assert "EUR" in status["message"] and f"{affected} companies" in status["message"]
    assert "provisional" in status["message"]
    latest = P.read(docs(tmp_path) / "latest.json")
    assert latest["provisional"] is True and latest["left"] == []
    assert all(row["move"]["status"] == "first" for row in latest["top"])     # no false movement
    assert P.read(docs(tmp_path) / "history" / "2026-12-31.json")["provisional"] is True

    # Day three: the rate is back. The provisional day is skipped; day one is the comparison.
    status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(infos=eur_for(4), fx=both),
                                NOW + timedelta(days=1))
    assert status["ok"] and status["message"] is None
    latest = P.read(docs(tmp_path) / "latest.json")
    assert latest["provisional"] is False and latest["previous_run"] == "2026-12-22"
    assert all(row["move"]["status"] != "new" for row in latest["top"])
    assert latest["left"] == []


def test_missing_rate_for_a_few_companies_stays_a_per_company_reason(tmp_path, sp500_only):
    infos = {t: P.info_for(i) for i, t in enumerate(P.TICKERS)}
    few = ["T001", "T002", "T004", "T007", "T008"]              # 5 of 500: under 20 and under 2%
    for ticker in few:
        infos[ticker].update(currency="CHF", financialCurrency="USD")
    status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(infos=infos), NOW)
    assert status["ok"] is True and status["message"] is None
    assert status["unscored"]["no_fx"] == len(few)
    assert P.read(docs(tmp_path) / "latest.json")["provisional"] is False


def gap_universe(total, **counts):
    """`total` companies in USD, of which counts[ccy] quote or report in another currency."""
    tickers = [f"C{i:04d}" for i in range(total)]
    cache = {t: {"at": "2026-12-30", "qt": "EQUITY", "sector": "Industrials", "ccy": "USD",
                 "fccy": "USD"} for t in tickers}
    todo = iter(tickers)
    for n, (ccy, count) in enumerate(counts.items()):
        for _ in range(count):
            cache[next(todo)]["fccy" if n % 2 else "ccy"] = ccy
    return make_universe(*tickers), cache


def test_fx_gap_thresholds():
    table = rates()                                            # has USD, EUR, HKD, CNY, JPY
    uni, cache = gap_universe(1700, CHF=19, SEK=20, EUR=300)
    assert pipeline.fx_gaps(uni, cache, table) == {"SEK": 20}  # 19 is under both thresholds
    uni, cache = gap_universe(1700, CHF=33, SEK=34)
    assert pipeline.fx_gaps(uni, cache, table) == {"CHF": 33, "SEK": 34}
    uni, cache = gap_universe(100, CHF=1, SEK=2)               # 2% of 100 is 2
    assert pipeline.fx_gaps(uni, cache, table) == {"SEK": 2}
    uni, cache = gap_universe(100, GBp=50, GBP=10)             # pence and pounds need no rate
    assert pipeline.fx_gaps(uni, cache, table) == {}


def test_fx_gap_ignores_companies_that_are_never_scored():
    uni, cache = gap_universe(100, CHF=30)
    for ticker, rec in cache.items():
        if rec["ccy"] == "CHF":
            rec["sector"] = "Financial Services"
    assert pipeline.fx_gaps(uni, cache, rates()) == {}
    uni, cache = gap_universe(100, CHF=30)
    uni = make_universe(*cache, excluded=[t for t, r in cache.items() if r["ccy"] == "CHF"])
    assert pipeline.fx_gaps(uni, cache, rates()) == {}


# ------------------------------------------------------ a missing index with no saved list

def sti_page(count=30):
    rows = "".join(f"<tr><td>SGX: S{i:02d}</td><td>Singapore {i} Ltd</td></tr>"
                   for i in range(count))
    return f"<table><tr><th>Stock symbol</th><th>Company</th></tr>{rows}</table>"


def test_missing_index_with_no_saved_list_makes_the_run_provisional(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INDICES", {k: config.INDICES[k] for k in ("sp500", "sti")})

    def both(index):
        return sti_page() if index == "sti" else P.fetch_page(index)

    # Day one: Singapore cannot be fetched and nothing is saved.
    status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(), NOW - timedelta(days=1))
    assert status["ok"] is True and status["indices"]["sti"]["source"] == "missing"
    assert "Straits Times" in status["message"] and "provisional" in status["message"]
    assert "S&P 500" not in status["message"]
    latest = P.read(docs(tmp_path) / "latest.json")
    assert latest["provisional"] is True
    assert P.read(docs(tmp_path) / "history" / "2026-12-30.json")["provisional"] is True

    # Day two: both lists arrive. The provisional day is not used for movement.
    status = pipeline.run_score(tmp_path, both, P.yahoo(), NOW)
    assert status["ok"] is True and status["message"] is None
    latest = P.read(docs(tmp_path) / "latest.json")
    assert latest["provisional"] is False and latest["previous_run"] is None

    # Day three: Singapore fails again, but now there is a saved list, so it is a full run.
    status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(), NOW + timedelta(days=1))
    assert status["indices"]["sti"]["source"] == "cached" and status["message"] is None
    latest = P.read(docs(tmp_path) / "latest.json")
    assert latest["provisional"] is False and latest["previous_run"] == "2026-12-31"


def test_guard_message_also_names_the_missing_index(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INDICES", {k: config.INDICES[k] for k in ("sp500", "hsi")})
    status = pipeline.run_score(tmp_path, P.fetch_page, P.yahoo(), NOW, max_refresh=20)
    assert status["ok"] is False
    assert "companies could be scored" in status["message"] and "Hang Seng" in status["message"]
