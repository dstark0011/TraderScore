import json
import re
from datetime import date, timedelta

import pytest

from traderscore import MODEL_VERSION, config, pipeline, store
from traderscore.markets import PriceFrame

from helpers import NOW, FakeYahoo, flat, utc

N = 500
TICKERS = [f"T{i:03d}" for i in range(N)]
SECTORS = ["Industrials", "Technology", "Healthcare"]
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def sp500_page() -> str:
    rows = "".join(f"<tr><td>{t}</td><td>Company {t} Inc.</td><td>"
                   f"{'Financials' if i % 25 == 0 else 'Industrials'}</td></tr>"
                   for i, t in enumerate(TICKERS))
    return ("<table><tr><th>Date</th><th>Added</th></tr><tr><td>x</td><td>y</td></tr></table>"
            "<table><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>"
            f"{rows}</table>")


def fetch_page(index):
    if index == "sp500":
        return sp500_page()
    raise RuntimeError("page unavailable")


@pytest.fixture(scope="module", autouse=True)
def one_index():
    """This module's universe is the S&P 500 alone.

    With the full table of eight indices the other seven would be "missing", and a missing
    index makes a run provisional (decision D; covered in test_pipeline_guards.py).
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "INDICES", {"sp500": config.INDICES["sp500"]})
        yield


def info_for(i: int) -> dict:
    mcap = 5e9 + i * 1e7
    return {"longName": f"Company T{i:03d} Inc.", "country": "United States",
            "quoteType": "EQUITY",
            "sector": "Financial Services" if i % 10 == 0 else SECTORS[i % 3],
            "industry": "Machinery", "currency": "USD", "financialCurrency": "USD",
            "marketCap": mcap, "sharesOutstanding": mcap / 100.0, "currentPrice": 100.0,
            "regularMarketTime": int(utc(2026, 12, 30, 21).timestamp()),
            "totalRevenue": 4e9, "ebitda": 6e8 + (i % 17) * 2e7,
            "freeCashflow": -1e8 if i % 7 == 3 else 2e8 + (i % 13) * 2e7,
            "netIncomeToCommon": 2.5e8 + (i % 11) * 1e7,
            "totalDebt": 9e9 if i % 11 == 5 else 5e8, "totalCash": 2e8,
            "returnOnEquity": 0.05 + (i % 19) * 0.01, "returnOnAssets": 0.02 + (i % 7) * 0.01,
            "operatingMargins": float("nan") if i % 50 == 1 else 0.05 + (i % 23) * 0.01}


def frame_for(i: int, end=date(2026, 12, 30)) -> PriceFrame:
    days = flat(date(2025, 11, 14), end)
    growth = -0.3 + (i % 31) * 0.03
    series = [(d, 100.0 * (1 + growth * k / len(days))) for k, (d, _) in enumerate(days)]
    return PriceFrame(close=list(series), adj_close=list(series))


def yahoo(**kw) -> FakeYahoo:
    kw.setdefault("frames", {t: frame_for(i) for i, t in enumerate(TICKERS)})
    kw.setdefault("infos", {t: info_for(i) for i, t in enumerate(TICKERS)})
    return FakeYahoo(**kw)


def read(path):
    def refuse(name):
        raise AssertionError(f"{name} found in {path}")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=refuse)


def docs(root):
    return root / "docs" / "data"


def check_latest(obj):
    assert obj["schema"] == 1 and obj["model_version"] == MODEL_VERSION
    assert DATE_RE.fullmatch(obj["run_date"]) and STAMP_RE.fullmatch(obj["generated_at"])
    assert isinstance(obj["provisional"], bool) and isinstance(obj["scored"], int)
    assert obj["previous_run"] is None or DATE_RE.fullmatch(obj["previous_run"])
    assert len(obj["top"]) == 10 and isinstance(obj["left"], list)
    for n, row in enumerate(obj["top"], start=1):
        assert set(row) == {"rank", "ticker", "name", "region", "country", "sector", "industry",
                            "score", "pillars", "metrics", "peer_group", "mcap_gbp", "price",
                            "currency", "price_date", "fundamentals_date", "flags", "move"}
        assert row["rank"] == n and row["region"] in config.REGIONS
        assert 0 <= row["score"] <= 100 and row["score"] == round(row["score"], 1)
        assert set(row["pillars"]) == {"quality", "value", "momentum"}
        assert all(0 <= v <= 100 for v in row["pillars"].values())
        assert set(row["metrics"]) == {"roe", "roa", "op_margin", "cash_conv", "fcf_yield",
                                       "earn_yield", "ebitda_ev", "net_debt_ebitda", "mom_12_1",
                                       "mom_6"}
        assert row["peer_group"] in ("sector", "all") and isinstance(row["mcap_gbp"], int)
        assert DATE_RE.fullmatch(row["price_date"]) and DATE_RE.fullmatch(row["fundamentals_date"])
        assert set(row["move"]) == {"status", "delta", "previous_rank", "days_in_top10",
                                    "first_seen"}
        assert row["move"]["status"] in ("first", "new", "up", "down", "same")
    scores = [row["score"] for row in obj["top"]]
    assert scores == sorted(scores, reverse=True)
    for item in obj["left"]:
        assert set(item) == {"ticker", "name", "previous_rank", "rank"}


def check_status(obj):
    assert set(obj) == {"schema", "attempted_at", "ok", "message", "last_published", "universe",
                        "fundamentals", "indices", "unscored", "fx_date"}
    assert STAMP_RE.fullmatch(obj["attempted_at"]) and isinstance(obj["ok"], bool)
    assert set(obj["universe"]) == {"total", "excluded", "with_fundamentals", "with_prices",
                                    "scored", "coverage"}
    assert set(obj["fundamentals"]) == {"refreshed", "failed", "oldest_used", "median_age_days",
                                        "rate_limited"}
    for item in obj["indices"].values():
        assert set(item) == {"source", "date", "count"}
        assert item["source"] in ("live", "cached", "missing")
    assert all(isinstance(v, int) for v in obj["unscored"].values())


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    root = tmp_path_factory.mktemp("scored")
    client = yahoo()
    status = pipeline.run_score(root, fetch_page, client, NOW)
    return root, client, status


@pytest.fixture
def repo(scored, tmp_path):
    import shutil
    root = tmp_path / "repo"
    shutil.copytree(scored[0], root)
    return root


# ------------------------------------------------------------------------------------ score

def test_complete_run_writes_valid_files(scored):
    root, client, status = scored
    assert status["ok"] is True and status["message"] is None
    assert status["last_published"] == "2026-12-31"
    latest = read(docs(root) / "latest.json")
    check_latest(latest)
    assert latest["run_date"] == "2026-12-31" and latest["provisional"] is False
    assert latest["previous_run"] is None and latest["left"] == []
    assert all(row["move"]["status"] == "first" for row in latest["top"])
    assert all(row["currency"] == "USD" and row["price_date"] == "2026-12-30"
               for row in latest["top"])

    scores = read(docs(root) / "scores.json")
    assert scores["columns"] == ["rank", "ticker", "name", "region", "sector", "score",
                                 "quality", "value", "momentum"]
    assert [r[0] for r in scores["rows"]] == list(range(1, len(scores["rows"]) + 1))
    assert len(scores["rows"]) == latest["scored"] >= config.MIN_SCORED_TO_PUBLISH
    assert [r[1] for r in scores["rows"][:10]] == [r["ticker"] for r in latest["top"]]

    snapshot = read(docs(root) / "history" / "2026-12-31.json")
    assert snapshot["date"] == "2026-12-31" and len(snapshot["top"]) == 50
    assert snapshot["top"][0] == [latest["top"][0]["ticker"], latest["top"][0]["score"]]
    assert snapshot["provisional"] is False and snapshot["model_version"] == MODEL_VERSION

    written = read(docs(root) / "status.json")
    check_status(written)
    assert written == status
    uni = written["universe"]
    assert uni["total"] == 500 and uni["excluded"] == 20 + 40      # wiki + Yahoo financials
    assert uni["with_fundamentals"] == 440 and uni["coverage"] == 1.0
    assert uni["with_prices"] == 440 and uni["scored"] == latest["scored"]
    assert written["indices"]["sp500"] == {"source": "live", "date": "2026-12-31", "count": 500}
    assert set(written["indices"]) == {"sp500"}
    assert written["fundamentals"]["refreshed"] == 480 and written["fx_date"] == "2026-12-30"
    assert written["fundamentals"]["median_age_days"] == 0
    assert {"negative_fcf", "high_debt"} <= set(written["unscored"])
    assert "excluded_financial" not in written["unscored"]
    assert sum(written["unscored"].values()) + uni["scored"] + uni["excluded"] == 500

    assert len(client.info_calls) == 480                            # pre-excluded never asked
    cache = read(root / "data" / "fundamentals.json")
    assert len(cache) == 480 and cache["T001"]["opm"] is None
    assert len((root / "data" / "fundamentals.json").read_text().splitlines()) == 482
    assert read(root / "data" / "fx.json")["rates"]["USD"]["rate"] == pytest.approx(0.8)
    assert len(read(root / "data" / "universe.json")["indices"]["sp500"]["members"]) == 500


def test_no_nan_in_any_output(scored):
    root = scored[0]
    files = list(root.rglob("*.json"))
    assert len(files) >= 7
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "NaN" not in text and "Infinity" not in text
        read(path)


def test_next_day_run_shows_movement_and_refreshes_nothing(repo):
    client = yahoo()
    before = (repo / "data" / "universe.json").read_bytes()
    status = pipeline.run_score(repo, fetch_page, client, NOW + timedelta(days=1))
    assert status["ok"] and client.info_calls == []
    latest = read(docs(repo) / "latest.json")
    check_latest(latest)
    assert latest["run_date"] == "2027-01-01" and latest["previous_run"] == "2026-12-31"
    assert all(row["move"]["status"] == "same" and row["move"]["days_in_top10"] == 2
               for row in latest["top"])
    assert (docs(repo) / "history" / "2027-01-01.json").exists()
    assert (repo / "data" / "universe.json").read_bytes() == before      # members unchanged
    assert status["indices"]["sp500"]["source"] == "live"


def test_same_day_rerun_gives_the_same_ranking(repo):
    first = read(docs(repo) / "latest.json")
    pipeline.run_score(repo, fetch_page, yahoo(), NOW + timedelta(hours=2))
    again = read(docs(repo) / "latest.json")
    assert again["top"] == first["top"] and again["previous_run"] is None
    assert len(list((docs(repo) / "history").iterdir())) == 1


def test_rate_limit_part_way_still_publishes(tmp_path):
    client = yahoo(limit_after=200)
    status = pipeline.run_score(tmp_path, fetch_page, client, NOW)
    assert status["ok"] is True and status["fundamentals"]["rate_limited"] is True
    assert status["fundamentals"]["refreshed"] == 200 and len(client.info_calls) == 200
    latest = read(docs(tmp_path) / "latest.json")
    check_latest(latest)
    assert latest["provisional"] is True and 30 <= latest["scored"] <= 200
    assert status["universe"]["coverage"] < config.PROVISIONAL_BELOW
    assert read(docs(tmp_path) / "history" / "2026-12-31.json")["provisional"] is True
    assert len(read(tmp_path / "data" / "fundamentals.json")) == 200

    # Next day the remaining companies are fetched, and the provisional day is not compared.
    client = yahoo()
    status = pipeline.run_score(tmp_path, fetch_page, client, NOW + timedelta(days=1))
    assert len(client.info_calls) == 280
    latest = read(docs(tmp_path) / "latest.json")
    assert latest["provisional"] is False and latest["previous_run"] is None
    assert latest["top"][0]["move"]["status"] == "first"


def test_low_price_coverage_leaves_published_files_untouched(repo):
    names = ["latest.json", "scores.json", "history/2026-12-31.json"]
    before = {n: (docs(repo) / n).read_bytes() for n in names}
    some = {t: frame_for(i) for i, t in enumerate(TICKERS) if i % 5 < 3}       # 60%
    status = pipeline.run_score(repo, fetch_page, yahoo(frames=some), NOW + timedelta(days=1))
    assert status["ok"] is False and "55%" in status["message"]
    assert status["last_published"] == "2026-12-31"
    assert {n: (docs(repo) / n).read_bytes() for n in names} == before
    assert not (docs(repo) / "history" / "2027-01-01.json").exists()
    check_status(read(docs(repo) / "status.json"))
    assert read(docs(repo) / "status.json")["attempted_at"] == "2027-01-01T05:40:00Z"


def test_too_few_scored_is_not_published(tmp_path):
    status = pipeline.run_score(tmp_path, fetch_page, yahoo(), NOW, max_refresh=20)
    assert status["ok"] is False and "companies could be scored" in status["message"]
    assert not (docs(tmp_path) / "latest.json").exists()
    assert len(read(tmp_path / "data" / "fundamentals.json")) == 20        # progress is kept


def test_no_fx_stops_cleanly(tmp_path):
    status = pipeline.run_score(tmp_path, fetch_page, yahoo(fx={}), NOW)
    assert status["ok"] is False and "Exchange rates" in status["message"]
    assert not (docs(tmp_path) / "latest.json").exists()
    check_status(read(docs(tmp_path) / "status.json"))


def test_no_company_lists_stops_cleanly(tmp_path):
    def nothing(index):
        raise RuntimeError("offline")
    status = pipeline.run_score(tmp_path, nothing, yahoo(), NOW)
    assert status["ok"] is False and "company lists" in status["message"]
    assert all(i["source"] == "missing" for i in status["indices"].values())


def test_cached_list_used_when_wikipedia_fails(repo):
    def nothing(index):
        raise RuntimeError("offline")
    status = pipeline.run_score(repo, nothing, yahoo(), NOW + timedelta(days=1))
    assert status["ok"] is True
    assert status["indices"]["sp500"] == {"source": "cached", "date": "2026-12-31",
                                          "count": 500}


def test_time_budget_stops_the_refresh(tmp_path):
    ticks = iter(range(0, 10_000_000, 100))
    status = pipeline.run_score(tmp_path, fetch_page, yahoo(), NOW,
                                monotonic=lambda: next(ticks))
    assert status["fundamentals"]["refreshed"] == config.REFRESH_TIME_BUDGET_S // 100


@pytest.mark.parametrize("text, expected", [
    ("", None), (None, None), ("  ", None), ("0", 0), ("250", 250), (" 2000 ", 2000),
    ("2001", None), ("-5", None), ("1.5", None), ("abc", None), ("1e3", None),
    ("$(id)", None), ("99999", None),
])
def test_max_refresh_input(text, expected):
    assert pipeline.parse_max_refresh(text) == expected


# ------------------------------------------------------------------- the prices file

def quote_rows(root):
    obj = read(docs(root) / "quotes.json")
    assert obj["columns"] == ["ticker", "name", "currency", "close", "date", "flag"]
    return obj, {r[0]: dict(zip(obj["columns"], r)) for r in obj["rows"]}


def test_prices_file_lists_every_priced_company_not_only_the_scored(scored):
    root, _client, status = scored
    obj, rows = quote_rows(root)
    assert set(obj) == {"schema", "run_date", "generated_at", "fx", "minor_units", "columns",
                        "rows", "splits_from", "splits"}
    assert obj["schema"] == 1 and obj["run_date"] == "2026-12-31"
    assert STAMP_RE.fullmatch(obj["generated_at"]) and DATE_RE.fullmatch(obj["splits_from"])
    assert obj["fx"] == {"USD": [pytest.approx(0.8), "2026-12-30"]}
    # 500 companies, 20 left out by their Wikipedia sector before any Yahoo call: 480 priced.
    assert len(rows) == 480 > status["universe"]["scored"]
    scores = {r[1] for r in read(docs(root) / "scores.json")["rows"]}
    assert scores < set(rows)                                       # every scored company
    assert "T003" in rows and "T003" not in scores                  # no free cash flow: unscored
    assert "T010" in rows and "T010" not in scores                  # a Yahoo financial
    assert "T000" not in rows and "T025" not in rows                # never fetched: no currency
    for row in rows.values():
        assert row["currency"] == "USD" and row["date"] == "2026-12-30" and row["flag"] == ""
        assert row["close"] > 0 and row["name"].startswith("Company T")
    top = read(docs(root) / "latest.json")["top"][0]
    assert rows[top["ticker"]]["close"] == pytest.approx(top["price"])
    assert rows[top["ticker"]]["date"] == top["price_date"]


def test_prices_file_is_overwritten_not_added_to(repo):
    before, old_rows = quote_rows(repo)
    gone = {"T003", "T004", "T007"}
    frames = {t: frame_for(i, end=date(2026, 12, 31)) for i, t in enumerate(TICKERS)
              if t not in gone}
    frames["T001"].splits.append((date(2026, 9, 7), 2.0))
    frames["T002"].close[-1] = (date(2026, 12, 31), frames["T002"].close[-2][1] * 3.5)
    client = yahoo(frames=frames)
    status = pipeline.run_score(repo, fetch_page, client, utc(2027, 1, 1, 5, 40))
    assert status["ok"] is True
    obj, rows = quote_rows(repo)
    assert obj["run_date"] == "2027-01-01" and obj["generated_at"] != before["generated_at"]
    assert set(rows) == set(old_rows) - gone                 # nothing kept from the old file
    assert all(row["date"] == "2026-12-31" for row in rows.values())
    assert rows["T002"]["flag"] == "suspect" and rows["T001"]["flag"] == ""
    assert obj["splits"] == {"T001": [["2026-09-07", 2.0]]}
    assert obj["splits_from"] == (date(2027, 1, 1)
                                  - timedelta(days=config.PRICE_LOOKBACK_DAYS)).isoformat()
    assert sorted(p.name for p in docs(repo).iterdir()) == [
        "history", "latest.json", "quotes.json", "scores.json", "status.json"]


def test_companies_yahoo_calls_financial_are_still_priced_but_never_counted(repo):
    client = yahoo()
    status = pipeline.run_score(repo, fetch_page, client, NOW + timedelta(days=1))
    asked, start = client.price_calls[0]
    assert len(client.price_calls) == 1
    assert start == date(2027, 1, 1) - timedelta(days=config.PRICE_LOOKBACK_DAYS)
    assert "T010" in asked and "T000" not in asked and len(asked) == 480
    assert status["universe"]["with_prices"] == 440          # coverage figures are unchanged
    assert "T010" in quote_rows(repo)[1]


def test_low_price_coverage_leaves_the_prices_file_untouched(repo):
    before = (docs(repo) / "quotes.json").read_bytes()
    some = {t: frame_for(i) for i, t in enumerate(TICKERS) if i % 5 < 3}
    status = pipeline.run_score(repo, fetch_page, yahoo(frames=some), NOW + timedelta(days=1))
    assert status["ok"] is False
    assert (docs(repo) / "quotes.json").read_bytes() == before


def test_prices_are_published_even_when_too_few_companies_are_scored(tmp_path):
    status = pipeline.run_score(tmp_path, fetch_page, yahoo(), NOW, max_refresh=20)
    assert status["ok"] is False and not (docs(tmp_path) / "latest.json").exists()
    _obj, rows = quote_rows(tmp_path)
    assert len(rows) == 20                                   # those whose currency is known


def test_nothing_about_a_portfolio_is_written(scored):
    names = sorted(p.relative_to(scored[0]).as_posix() for p in scored[0].rglob("*.json"))
    assert names == ["data/fundamentals.json", "data/fx.json", "data/universe.json",
                     "docs/data/history/2026-12-31.json", "docs/data/latest.json",
                     "docs/data/quotes.json", "docs/data/scores.json", "docs/data/status.json"]
    for name in names:
        text = (scored[0] / name).read_text(encoding="utf-8")
        assert "portfolio" not in text and "units" not in text.replace("minor_units", "")


def test_command_line_has_only_the_score_command(monkeypatch):
    from traderscore import __main__ as cli
    for removed in ("portfolio", "reply"):
        with pytest.raises(SystemExit):
            cli.main([removed])
    seen = {}
    monkeypatch.setattr(cli, "YahooClient", lambda: "yahoo")
    monkeypatch.setattr(cli.pipeline, "run_score",
                        lambda root, fetch, yahoo, now, max_refresh: seen.update(
                            root=root, yahoo=yahoo, max_refresh=max_refresh))
    monkeypatch.setenv("MAX_REFRESH", "250")
    assert cli.main(["--root", "x", "score"]) == 0
    assert str(seen["root"]) == "x" and seen["yahoo"] == "yahoo" and seen["max_refresh"] == 250
