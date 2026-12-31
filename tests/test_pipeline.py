import json
import re
from datetime import date, timedelta

import pytest

from traderscore import MODEL_VERSION, config, pipeline, store
from traderscore.markets import PriceFrame, Quote

from helpers import NOW, FakeGitHub, FakeYahoo, flat, issue, usd_quote, utc

OWNER = "dstark0011"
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


def check_portfolio(obj):
    assert obj["schema"] == 1 and obj["stake_gbp"] == 500.0 and STAMP_RE.fullmatch(obj["updated_at"])
    assert set(obj["summary"]) == {"open_count", "closed_count", "contributed", "open_value",
                                   "closed_proceeds", "total_value", "pnl", "pnl_pct",
                                   "realised", "unrealised"}
    for pos in obj["open"]:
        assert set(pos) == {"id", "ticker", "name", "currency", "opened_at", "open_issue",
                            "entry_price", "entry_price_date", "entry_fx", "units", "cost_gbp",
                            "price", "price_date", "fx", "value_gbp", "pnl_gbp", "pnl_pct",
                            "price_effect_gbp", "fx_effect_gbp", "price_state", "stale_runs",
                            "suspect_runs", "splits_through", "splits", "in_universe", "rank",
                            "score"}
        assert pos["price_state"] in ("ok", "stale", "suspect")
    for pos in obj["closed"]:
        assert set(pos) == {"id", "ticker", "name", "currency", "opened_at", "open_issue",
                            "entry_price", "entry_price_date", "entry_fx", "units", "cost_gbp",
                            "closed_at", "close_issue", "exit_price", "exit_price_date",
                            "exit_fx", "proceeds_gbp", "pnl_gbp", "pnl_pct", "price_effect_gbp",
                            "fx_effect_gbp", "splits"}
    assert all(isinstance(n, int) for n in obj["handled_issues"])
    assert set(obj["rejected_issues"]) <= {str(n) for n in obj["handled_issues"]}
    assert set(obj["issues_status"]) == {"ok", "message", "unanswered"}
    # Every displayed total is the exact sum of the displayed parts.
    s = obj["summary"]
    assert round(sum(p["value_gbp"] for p in obj["open"]), 2) == s["open_value"]
    assert round(sum(p["proceeds_gbp"] for p in obj["closed"]), 2) == s["closed_proceeds"]
    assert round(s["open_value"] + s["closed_proceeds"], 2) == s["total_value"]
    assert round(s["realised"] + s["unrealised"], 2) == s["pnl"]
    for pos in obj["open"] + obj["closed"]:
        assert round(pos["price_effect_gbp"] + pos["fx_effect_gbp"], 2) == pos["pnl_gbp"]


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


# -------------------------------------------------------------------------------- portfolio

TRACK_NOW = utc(2026, 12, 31, 14, 2)


def quotes(**prices):
    return {t: usd_quote(p, date(2026, 12, 30)) for t, p in prices.items()}


def sweep(repo, issues, client=None, now=TRACK_NOW, only_sweep=True, owner=OWNER):
    client = client or yahoo(quotes=quotes(T001=200.0, T002=50.0, T003=10.0))
    github = FakeGitHub(issues)
    results = pipeline.run_portfolio(repo, client, github, now, owner, only_sweep=only_sweep)
    return results, client, github


def saved(repo):
    return read(docs(repo) / "portfolio.json")


def test_track_opens_a_position(repo):
    results, _, _ = sweep(repo, [issue(12, "track T001")])
    assert len(results) == 1 and results[0]["number"] == 12
    assert results[0]["close"] == "completed" and "`T001`" in results[0]["comment"]
    pf = saved(repo)
    check_portfolio(pf)
    pos = pf["open"][0]
    assert pos["id"] == "T001-12" and pos["name"] == "Company T001 Inc."
    assert pos["units"] == 3.125 and pos["entry_fx"] == pytest.approx(0.8)
    assert pos["in_universe"] is True
    assert pf["handled_issues"] == [12] and pf["summary"]["contributed"] == 500.0
    history = read(docs(repo) / "portfolio_history.json")
    assert history["rows"] == [["2026-12-31", 500.0, 500.0, 1]]


def test_rank_and_score_come_from_the_latest_scores(repo):
    top = read(docs(repo) / "latest.json")["top"][0]
    client = yahoo(quotes={top["ticker"]: usd_quote(100.0, date(2026, 12, 30))})
    sweep(repo, [issue(1, f"track {top['ticker']}")], client=client)
    pos = saved(repo)["open"][0]
    assert pos["rank"] == 1 and pos["score"] == top["score"]


def test_financial_company_in_the_universe_can_be_tracked(repo):
    client = yahoo(quotes={"T000": usd_quote(100.0, date(2026, 12, 30))})
    results, _, _ = sweep(repo, [issue(1, "track T000")], client=client)
    assert results[0]["outcome"] == "opened"
    pos = saved(repo)["open"][0]
    assert pos["rank"] is None and pos["score"] is None and pos["name"] == "Company T000 Inc."


def test_push_then_failed_reply_does_not_open_twice(repo):
    issues = [issue(12, "track T001")]
    first, client, github = sweep(repo, issues)
    github.fail_replies = True
    assert pipeline.run_reply(github, first) == 1          # reply fails; issue stays open
    before = saved(repo)

    second, client2, github2 = sweep(repo, issues, now=TRACK_NOW + timedelta(minutes=5))
    assert [r["outcome"] for r in second] == ["opened"]
    assert second[0]["comment"] == first[0]["comment"] and second[0]["close"] == "completed"
    after = saved(repo)
    for key in ("open", "closed", "summary", "handled_issues"):
        assert after[key] == before[key]              # the action is never repeated
    assert after["issues_status"]["ok"] is True and after["issues_status"]["unanswered"] == [12]
    assert "sent again" in after["issues_status"]["message"]
    assert client2.quote_calls == []
    assert pipeline.run_reply(github2, second) == 0
    assert github2.comments == [(12, first[0]["comment"])]
    assert github2.closed == [(12, "completed")]
    assert len(saved(repo)["open"]) == 1


def test_failed_reply_after_untrack_is_resent(repo):
    sweep(repo, [issue(1, "track T001")])
    issues = [issue(2, "untrack T001")]
    first, _, _ = sweep(repo, issues)
    second, _, _ = sweep(repo, issues)
    assert [r["outcome"] for r in second] == ["closed"]
    assert second[0]["comment"] == first[0]["comment"]
    pf = saved(repo)
    assert pf["open"] == [] and len(pf["closed"]) == 1


def test_duplicate_unknown_and_not_open(repo):
    sweep(repo, [issue(1, "track T001")])
    results, _, _ = sweep(repo, [issue(2, "track T001"), issue(3, "track ZZZZ"),
                                 issue(4, "untrack T002")])
    assert [(r["number"], r["outcome"], r["close"]) for r in results] == [
        (2, "duplicate", "not_planned"), (3, "unknown_ticker", "not_planned"),
        (4, "not_open", "not_planned")]
    pf = saved(repo)
    check_portfolio(pf)
    # Every decision is recorded, not only the ones that changed a position (defect 6).
    assert len(pf["open"]) == 1 and pf["handled_issues"] == [1, 2, 3, 4]
    assert pf["rejected_issues"] == {"2": {"outcome": "duplicate", "ticker": "T001"},
                                     "3": {"outcome": "unknown_ticker", "ticker": "ZZZZ"},
                                     "4": {"outcome": "not_open", "ticker": "T002"}}


def test_non_owner_and_pull_requests_are_ignored(repo):
    results, client, _ = sweep(repo, [issue(1, "track T001", login="mallory"),
                                      issue(2, "track T002", pull_request=True),
                                      issue(3, "track T003", login="")])
    assert results == [] and client.quote_calls == []
    assert not (docs(repo) / "portfolio.json").exists()


def test_owner_check_is_case_insensitive(repo):
    results, _, _ = sweep(repo, [issue(1, "track T001", login="DStark0011")])
    assert [r["outcome"] for r in results] == ["opened"]


def test_owner_issues_that_are_not_commands_are_left_completely_alone(repo):
    """Decision C: only the exact grammar acts. Nothing else is closed or commented on."""
    results, client, github = sweep(repo, [
        issue(1, "Track page is slow"), issue(2, "Bug: chart is wrong"), issue(3, "untrack"),
        issue(4, "track $(curl evil)"), issue(5, "track T001 please"),
        issue(6, "Untrack whatever this is"), issue(7, "track T001\tnow"),
        issue(8, "track T001.XX")])
    assert results == [] and client.quote_calls == []
    assert pipeline.run_reply(github, results) == 0
    assert github.comments == [] and github.closed == []
    assert not (docs(repo) / "portfolio.json").exists()


def test_temporary_price_failure_stays_open(repo):
    client = yahoo(quotes={})
    results, _, github = sweep(repo, [issue(1, "track T001"), issue(2, "track T002", comments=1)],
                               client=client)
    assert [(r["number"], r["outcome"], r["close"]) for r in results] == [
        (1, "unavailable", None), (2, "unavailable", None)]
    assert "stays open" in results[0]["comment"] and results[1]["comment"] is None
    assert not (docs(repo) / "portfolio.json").exists()
    pipeline.run_reply(github, results)
    assert github.closed == [] and [n for n, _ in github.comments] == [1]
    # The next run has a price, and the same issue opens the position.
    results, _, _ = sweep(repo, [issue(1, "track T001", comments=1)])
    assert [r["outcome"] for r in results] == ["opened"]


def test_missing_fx_is_a_temporary_failure(repo):
    client = yahoo(quotes={"T001": Quote("CHF", [(date(2026, 12, 30), 10.0)], [])})
    results, _, _ = sweep(repo, [issue(1, "track T001")], client=client)
    assert results[0]["outcome"] == "unavailable" and results[0]["close"] is None


def test_several_issues_in_one_sweep(repo):
    results, _, _ = sweep(repo, [issue(5, "untrack T003"), issue(4, "track T001"),
                                 issue(1, "track T001"), issue(3, "untrack T001"),
                                 issue(2, "track T002")])
    assert [(r["number"], r["outcome"]) for r in results] == [
        (1, "opened"), (2, "opened"), (3, "closed"), (4, "opened"), (5, "not_open")]
    pf = saved(repo)
    check_portfolio(pf)
    assert [p["id"] for p in pf["open"]] == ["T002-2", "T001-4"]
    assert [p["id"] for p in pf["closed"]] == ["T001-1"]
    assert pf["handled_issues"] == [1, 2, 3, 4, 5]
    assert pf["summary"]["contributed"] == 1500.0 and pf["summary"]["total_value"] == 1500.0
    assert read(docs(repo) / "portfolio_history.json")["rows"] == [
        ["2026-12-31", 1500.0, 1500.0, 2]]


def test_daily_valuation_updates_positions_and_history(repo):
    sweep(repo, [issue(1, "track T001"), issue(2, "track T002")])
    next_day = utc(2027, 1, 1, 6, 30)
    client = yahoo(quotes={"T001": usd_quote(220.0, date(2026, 12, 31))},
                   fx={"USD": (1.25, date(2026, 12, 31))})
    results, _, _ = sweep(repo, [], client=client, now=next_day, only_sweep=False)
    assert results == []
    pf = saved(repo)
    check_portfolio(pf)
    one, two = pf["open"]
    assert one["price"] == 220.0 and one["value_gbp"] == 550.0 and one["price_state"] == "ok"
    assert one["price_effect_gbp"] == 50.0 and one["fx_effect_gbp"] == 0.0
    assert two["price_state"] == "stale" and two["stale_runs"] == 1 and two["value_gbp"] == 500.0
    assert pf["summary"]["total_value"] == 1050.0 and pf["summary"]["pnl"] == 50.0
    assert read(docs(repo) / "portfolio_history.json")["rows"] == [
        ["2026-12-31", 1000.0, 1000.0, 2], ["2027-01-01", 1050.0, 1000.0, 2]]


def test_only_sweep_does_not_revalue_existing_positions(repo):
    sweep(repo, [issue(1, "track T001")])
    client = yahoo(quotes=quotes(T001=400.0, T002=50.0))
    sweep(repo, [issue(2, "track T002")], client=client, now=utc(2027, 1, 1, 15))
    pf = saved(repo)
    assert pf["open"][0]["price"] == 200.0 and pf["open"][0]["value_gbp"] == 500.0
    assert client.quote_calls == ["T002"]


def test_nothing_to_do_writes_nothing(repo):
    results, _, _ = sweep(repo, [])
    assert results == []
    results, _, _ = sweep(repo, [], only_sweep=False)
    assert results == [] and not (docs(repo) / "portfolio.json").exists()
    assert pipeline.run_portfolio(repo, yahoo(), None, TRACK_NOW, OWNER) == []


def test_corrupt_portfolio_stops_the_run(repo):
    docs(repo).mkdir(parents=True, exist_ok=True)
    (docs(repo) / "portfolio.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(store.CorruptFile):
        sweep(repo, [issue(1, "track T001")])
    assert (docs(repo) / "portfolio.json").read_text(encoding="utf-8") == "{not json"


def test_reply_sends_comment_then_close(repo):
    results, _, github = sweep(repo, [issue(1, "track T001"), issue(2, "track ZZZZ")])
    assert pipeline.run_reply(github, results) == 0
    assert [n for n, _ in github.comments] == [1, 2]
    assert github.closed == [(1, "completed"), (2, "not_planned")]
    assert pipeline.run_reply(github, "garbage") == 0
    assert pipeline.run_reply(github, [{"nonsense": True}]) == 1


def test_command_line_reply_and_results_file(repo, monkeypatch, tmp_path):
    from traderscore import __main__ as cli
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    results = tmp_path / "results.json"
    store.save(results, [{"number": 1, "comment": "x", "close": "completed"}])
    assert cli.main(["--root", str(repo), "reply", "--in", str(results)]) == 0
