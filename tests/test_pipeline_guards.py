"""Regression tests for the faults an independent tester found in the two pipelines.

Each test names the behaviour it protects. Fakes only; nothing here uses the network.
"""
from datetime import date, timedelta

import pytest

from traderscore import config, metrics, pipeline, portfolio, store
from traderscore.fx import Rates
from traderscore.markets import Quote

import test_pipeline as P
from helpers import NOW, FakeGitHub, FakeYahoo, flat, issue, make_universe, rates, usd_quote, utc

OWNER = "dstark0011"
TRACK_NOW = utc(2026, 12, 31, 14, 2)


@pytest.fixture
def sp500_only(monkeypatch):
    monkeypatch.setattr(config, "INDICES", {"sp500": config.INDICES["sp500"]})


def docs(root):
    return root / "docs" / "data"


def saved(root):
    return P.read(docs(root) / "portfolio.json")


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


# ----------------------------------------------------------------- portfolio: quote window

class WindowedYahoo(FakeYahoo):
    """Like Yahoo: a quote holds only the bars and splits from `start` onwards."""

    def __init__(self, bars, splits=(), **kw):
        super().__init__(**kw)
        self.bars, self.splits, self.starts = list(bars), list(splits), []

    def fetch_quote(self, ticker, start):
        self.starts.append((ticker, start))
        return Quote("USD", [b for b in self.bars if b[0] >= start],
                     [s for s in self.splits if s[0] >= start])


def old_position(root, opened=date(2026, 8, 3), price=200.0):
    pf = portfolio.empty()
    portfolio.open_position(pf, "T001", "X", usd_quote(price, opened), rates(),
                            utc(opened.year, opened.month, opened.day + 1), 1)
    store.save(docs(root) / "portfolio.json", portfolio.finish(pf, utc(2026, 8, 4)))
    return pf


def split_market():
    bars = [(d, 200.0 if d < date(2026, 9, 7) else 100.0)
            for d, _ in flat(date(2026, 7, 1), date(2026, 12, 30))]
    return WindowedYahoo(bars, [(date(2026, 9, 7), 2.0)])


def test_daily_valuation_after_a_long_gap_applies_the_split(tmp_path):
    old_position(tmp_path)
    client = split_market()
    pipeline.run_portfolio(tmp_path, client, None, NOW, OWNER)
    pos = saved(tmp_path)["open"][0]
    assert pos["units"] == 6.25 and pos["entry_price"] == 100.0 and pos["value_gbp"] == 500.0
    assert pos["splits"] == [{"date": "2026-09-07", "ratio": 2.0}]
    assert pos["price_state"] == "ok"                   # not mistaken for a suspect halving
    assert client.starts == [("T001", date(2026, 7, 29))]     # 3 Aug less the 5-day margin


def test_untrack_and_valuation_in_one_run_fetch_the_long_window_once(tmp_path):
    old_position(tmp_path)
    client = split_market()
    results = pipeline.run_portfolio(tmp_path, client, FakeGitHub([issue(2, "untrack T001")]),
                                     NOW, OWNER)
    assert [r["outcome"] for r in results] == ["closed"]
    assert saved(tmp_path)["closed"][0]["proceeds_gbp"] == 500.0
    assert client.starts == [("T001", date(2026, 7, 29))]


def test_quote_start_uses_the_position_and_never_less_than_the_default_window():
    assert pipeline.quote_start(None, NOW) == date(2026, 11, 26)             # 30 + 5 days
    recent = {"splits_through": "2026-12-30", "entry_price_date": "2026-12-01"}
    assert pipeline.quote_start(recent, NOW) == date(2026, 11, 26)
    old = {"splits_through": "2026-03-10", "entry_price_date": "2026-01-05"}
    assert pipeline.quote_start(old, NOW) == date(2026, 3, 5)
    assert pipeline.quote_start({"splits_through": None, "entry_price_date": "2026-01-05"},
                                NOW) == date(2025, 12, 31)
    assert pipeline.quote_start({"splits_through": "garbage"}, NOW) == date(2026, 11, 26)


def test_a_short_window_quote_is_never_reused_for_a_longer_one():
    client = WindowedYahoo(flat(date(2026, 1, 1), date(2026, 12, 30)))
    market = pipeline._Market(client, Rates(), NOW)
    short = market.quote("T001")                                     # default window
    assert short.bars[0][0] >= date(2026, 11, 26)
    long = market.quote("T001", date(2026, 3, 5))
    assert long.bars[0][0] == date(2026, 3, 5) and len(client.starts) == 2
    assert market.quote("T001") is long and market.quote("T001", date(2026, 6, 1)) is long
    assert len(client.starts) == 2                    # a longer window serves a shorter request
    market.quote("T001", date(2026, 1, 1))
    assert len(client.starts) == 3


# --------------------------------------------------------- portfolio: issues act only once

@pytest.fixture
def repo(tmp_path):
    store.save(tmp_path / "data" / "universe.json", {"indices": {"sp500": {
        "fetched": "2026-12-30",
        "members": [{"ticker": t, "name": f"Company {t}", "wiki_sector": None}
                    for t in ("T001", "T002", "T003")]}}})
    return tmp_path


def sweep(root, issues, quotes=None, now=TRACK_NOW, only_sweep=True, github=None):
    quotes = quotes if quotes is not None else {
        t: usd_quote(100.0, date(2026, 12, 30)) for t in ("T001", "T002", "T003")}
    github = github or FakeGitHub(issues)
    client = FakeYahoo(quotes=quotes)
    return pipeline.run_portfolio(root, client, github, now, OWNER, only_sweep=only_sweep), client


def test_unanswered_duplicate_cannot_open_a_position_later(repo):
    sweep(repo, [issue(1, "track T001")])
    stuck = issue(2, "track T001")
    first, _ = sweep(repo, [stuck])                       # "duplicate"; the reply never arrives
    sweep(repo, [issue(3, "untrack T001")])
    again, client = sweep(repo, [stuck])                  # still open on GitHub
    pf = saved(repo)
    assert pf["open"] == [] and len(pf["closed"]) == 1 and pf["handled_issues"] == [1, 2, 3]
    assert [(r["number"], r["outcome"], r["close"]) for r in again] == [
        (2, "duplicate", "not_planned")]
    assert again[0]["comment"] == first[0]["comment"] and client.quote_calls == []


def test_unanswered_untrack_cannot_close_a_later_position(repo):
    stuck = issue(1, "untrack T001")
    first, _ = sweep(repo, [stuck])                       # "not open"; the reply never arrives
    sweep(repo, [issue(2, "track T001")])
    again, _ = sweep(repo, [stuck])
    pf = saved(repo)
    assert [p["id"] for p in pf["open"]] == ["T001-2"] and pf["closed"] == []
    assert [(r["outcome"], r["close"]) for r in again] == [("not_open", "not_planned")]
    assert again[0]["comment"] == first[0]["comment"]


def test_unanswered_unknown_ticker_cannot_act_once_the_ticker_joins_the_lists(repo):
    stuck = issue(1, "track ZZZZ")
    sweep(repo, [stuck])
    cache = store.load(repo / "data" / "universe.json", None)
    cache["indices"]["sp500"]["members"].append({"ticker": "ZZZZ", "name": "Z", "wiki_sector": None})
    store.save(repo / "data" / "universe.json", cache)
    again, client = sweep(repo, [stuck], quotes={"ZZZZ": usd_quote(10.0, date(2026, 12, 30))})
    assert saved(repo)["open"] == [] and client.quote_calls == []
    assert [r["outcome"] for r in again] == ["unknown_ticker"]


def test_editing_the_title_of_a_handled_issue_does_not_act_again(repo):
    sweep(repo, [issue(1, "track T001")])
    again, client = sweep(repo, [issue(1, "track T002")])           # same number, new title
    assert [p["ticker"] for p in saved(repo)["open"]] == ["T001"]
    assert [(r["outcome"], r["close"]) for r in again] == [("opened", "completed")]
    assert "`T001`" in again[0]["comment"] and client.quote_calls == []
    again, _ = sweep(repo, [issue(1, "Thanks, that worked")])       # no longer a command
    assert [(r["number"], r["outcome"]) for r in again] == [(1, "opened")]
    assert len(saved(repo)["open"]) == 1


def test_a_handled_issue_whose_stored_result_is_gone_still_cannot_act(repo):
    sweep(repo, [issue(1, "track T001")])
    sweep(repo, [issue(2, "track T001")])
    pf = saved(repo)
    assert pf["rejected_issues"] == {"2": {"outcome": "duplicate", "ticker": "T001"}}
    pf["rejected_issues"] = {}                            # as after the 50 newest are kept
    store.save(docs(repo) / "portfolio.json", pf)
    sweep(repo, [issue(3, "untrack T001")])
    again, _ = sweep(repo, [issue(2, "track T001")])
    assert [r["outcome"] for r in again] == ["handled"]
    assert "already dealt with" in again[0]["comment"] and saved(repo)["open"] == []


def test_temporary_failure_is_not_a_decision(repo):
    results, _ = sweep(repo, [issue(1, "track T001")], quotes={})
    assert [(r["outcome"], r["close"]) for r in results] == [("unavailable", None)]
    assert not (docs(repo) / "portfolio.json").exists()
    results, _ = sweep(repo, [issue(1, "track T001", comments=1)])
    assert [r["outcome"] for r in results] == ["opened"]


# ------------------------------------------------------------- portfolio: entry price check

def jumpy(latest, previous=100.0):
    return Quote("USD", [(date(2026, 12, 28), previous), (date(2026, 12, 29), previous),
                         (date(2026, 12, 30), latest)], [])


@pytest.mark.parametrize("latest", [301.0, 33.0])
def test_track_is_refused_when_the_latest_price_looks_wrong(repo, latest):
    stuck = issue(1, "track T001")
    results, _ = sweep(repo, [stuck], quotes={"T001": jumpy(latest)})
    assert [(r["number"], r["outcome"], r["close"]) for r in results] == [
        (1, "price_suspect", "not_planned")]
    assert "looks wrong" in results[0]["comment"] and "next daily run" in results[0]["comment"]
    pf = saved(repo)
    assert pf["open"] == [] and pf["handled_issues"] == [1]
    assert pf["summary"]["contributed"] == 0.0
    assert not (docs(repo) / "portfolio_history.json").exists()
    # The same issue cannot open a position later; a new request can.
    again, _ = sweep(repo, [stuck], quotes={"T001": jumpy(100.0)})
    assert [r["outcome"] for r in again] == ["price_suspect"] and saved(repo)["open"] == []
    fresh, _ = sweep(repo, [issue(2, "track T001")], quotes={"T001": jumpy(100.0)})
    assert [r["outcome"] for r in fresh] == ["opened"]


def test_track_is_allowed_at_exactly_three_times_the_previous_close(repo):
    results, _ = sweep(repo, [issue(1, "track T001")], quotes={"T001": jumpy(300.0)})
    assert [r["outcome"] for r in results] == ["opened"]
    assert saved(repo)["open"][0]["entry_price"] == 300.0


# -------------------------------------------------- portfolio: GitHub failures and valuation

class BrokenGitHub(FakeGitHub):
    def list_open_issues(self, creator):
        raise RuntimeError("410 Gone: issues are disabled for this repository")


def test_valuation_still_runs_when_issues_cannot_be_listed(repo, caplog):
    sweep(repo, [issue(1, "track T001")])
    next_day = utc(2027, 1, 1, 6, 30)
    quotes = {"T001": usd_quote(110.0, date(2026, 12, 31))}
    with caplog.at_level("WARNING"):
        results, _ = sweep(repo, [], quotes=quotes, now=next_day, only_sweep=False,
                           github=BrokenGitHub())
    assert results == [] and "could not be read" in caplog.text
    pf = saved(repo)
    assert pf["open"][0]["price"] == 110.0 and pf["open"][0]["value_gbp"] == 550.0
    assert pf["issues_status"]["ok"] is False
    assert "could not be read" in pf["issues_status"]["message"]
    assert P.read(docs(repo) / "portfolio_history.json")["rows"][-1] == [
        "2027-01-01", 550.0, 500.0, 1]

    # Once GitHub answers again the report clears.
    sweep(repo, [], quotes=quotes, now=next_day + timedelta(days=1), only_sweep=False)
    assert saved(repo)["issues_status"] == {"ok": True, "message": None, "unanswered": []}


def test_a_listing_that_is_not_a_list_is_treated_as_a_failure(repo):
    class Odd(FakeGitHub):
        def list_open_issues(self, creator):
            return {"message": "Not Found"}
    sweep(repo, [], github=Odd())
    assert saved(repo)["issues_status"]["ok"] is False


def test_failed_replies_are_counted_and_do_not_undo_the_valuation(repo, capsys, monkeypatch):
    from traderscore import __main__ as cli
    results, _ = sweep(repo, [issue(1, "track T001"), issue(2, "track ZZZZ")])
    before = (docs(repo) / "portfolio.json").read_bytes()
    github = FakeGitHub()
    github.fail_replies = True
    assert pipeline.run_reply(github, results) == 2
    assert (docs(repo) / "portfolio.json").read_bytes() == before

    monkeypatch.setattr(cli, "_github", lambda: github)
    out = repo / "results.json"
    store.save(out, results)
    assert cli.main(["--root", str(repo), "reply", "--in", str(out)]) == 0
    assert "::warning" in capsys.readouterr().out
    github.fail_replies = False
    assert cli.main(["--root", str(repo), "reply", "--in", str(out)]) == 0
    assert "::warning" not in capsys.readouterr().out
    assert github.closed == [(1, "completed"), (2, "not_planned")]
