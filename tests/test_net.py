from datetime import date, datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from traderscore import config, net_wiki
from traderscore.net_github import GitHubClient
from traderscore.net_yahoo import (MAX_CONSECUTIVE_FAILURES, RateLimited, RefreshStopped,
                                   YahooClient)

FIELDS = ["Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends", "Stock Splits"]
DAYS = pd.to_datetime(["2026-12-28", "2026-12-29", "2026-12-30"])


class YFRateLimitError(Exception):
    pass


def frame_for(tickers, nan_for=(), split_for=()):
    data = {}
    for t in tickers:
        close = [float("nan"), 11.0, 12.0] if t in nan_for else [10.0, 11.0, 12.0]
        for f in FIELDS:
            if f == "Stock Splits":
                data[(t, f)] = [0.0, 2.0, 0.0] if t in split_for else [0.0, 0.0, 0.0]
            elif f == "Adj Close":
                data[(t, f)] = [c * 0.5 for c in close]
            elif f in ("Volume", "Dividends"):
                data[(t, f)] = [0.0, 0.0, 0.0]
            else:
                data[(t, f)] = close
    return pd.DataFrame(data, index=DAYS, columns=pd.MultiIndex.from_tuples(list(data)))


class FakeTicker:
    def __init__(self, yf, symbol):
        self.yf, self.symbol = yf, symbol
        self.history_metadata = {"currency": "GBp"}

    @property
    def info(self):
        self.yf.info_calls.append(self.symbol)
        outcome = self.yf.info_script.pop(0) if self.yf.info_script else {"quoteType": "EQUITY"}
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def history(self, **kwargs):
        self.yf.history_calls.append((self.symbol, kwargs))
        if self.symbol == "BROKEN":
            raise RuntimeError("no data")
        single = frame_for([self.symbol], split_for=[self.symbol])[self.symbol]
        single.index = single.index.tz_localize("Europe/London")
        return single


class FakeYF:
    def __init__(self, unavailable_first=(), never=()):
        self.exceptions = SimpleNamespace(YFRateLimitError=YFRateLimitError)
        self.config = SimpleNamespace(network=SimpleNamespace(retries=0))
        self.download_calls = []
        self.unavailable_first = set(unavailable_first)
        self.never = set(never)
        self.info_calls, self.info_script, self.history_calls = [], [], []

    def download(self, tickers, **kwargs):
        self.download_calls.append((list(tickers), kwargs))
        have = [t for t in tickers if t not in self.unavailable_first and t not in self.never]
        self.unavailable_first -= set(tickers)
        return frame_for(have, nan_for={"T003"}, split_for={"T004"}) if have else pd.DataFrame()

    def Ticker(self, symbol):
        return FakeTicker(self, symbol)


def client(yf):
    sleeps = []
    c = YahooClient(yf=yf, sleep=sleeps.append, rng=lambda: 0.5,
                    clock=lambda: datetime(2026, 12, 31, 5, 40, tzinfo=timezone.utc))
    return c, sleeps


def test_sets_retry_count():
    yf = FakeYF()
    client(yf)
    assert yf.config.network.retries == 2


def test_prices_are_fetched_in_batches_of_50_with_pauses():
    yf = FakeYF()
    c, sleeps = client(yf)
    tickers = [f"T{i:03d}" for i in range(120)]
    got = c.fetch_prices(tickers, date(2025, 11, 16))
    assert [len(call[0]) for call in yf.download_calls] == [50, 50, 20]
    assert sleeps == [2, 2]
    kwargs = yf.download_calls[0][1]
    assert kwargs == {"start": "2025-11-16", "interval": "1d", "auto_adjust": False,
                      "actions": True, "group_by": "ticker", "threads": 4, "progress": False}
    assert len(got) == 120
    assert got["T000"].close == [(date(2026, 12, 28), 10.0), (date(2026, 12, 29), 11.0),
                                 (date(2026, 12, 30), 12.0)]
    assert got["T000"].adj_close[-1] == (date(2026, 12, 30), 6.0)
    assert got["T003"].close == [(date(2026, 12, 29), 11.0), (date(2026, 12, 30), 12.0)]
    assert got["T004"].splits == [(date(2026, 12, 29), 2.0)] and got["T000"].splits == []


def test_missing_tickers_are_retried_once_in_batches_of_25():
    missing = [f"T{i:03d}" for i in range(10, 40)]
    yf = FakeYF(unavailable_first=missing[:28], never=missing[28:])
    c, sleeps = client(yf)
    got = c.fetch_prices([f"T{i:03d}" for i in range(60)], date(2025, 11, 16))
    assert [len(call[0]) for call in yf.download_calls] == [50, 10, 25, 5]
    assert yf.download_calls[2][0] == missing[:25]
    assert sleeps == [2, 30, 2]
    assert len(got) == 58 and "T038" not in got and "T039" not in got
    assert len(yf.download_calls) == 4                       # retried once only


def test_download_error_is_contained():
    yf = FakeYF()
    yf.download = lambda tickers, **kw: (_ for _ in ()).throw(RuntimeError("boom"))
    c, sleeps = client(yf)
    assert c.fetch_prices(["AAA"], date(2026, 1, 1)) == {}
    assert sleeps == [30]


def test_single_level_columns_for_one_ticker():
    yf = FakeYF()
    yf.download = lambda tickers, **kw: frame_for(["AAA"])["AAA"]
    c, _ = client(yf)
    assert c.fetch_prices(["AAA"], date(2026, 1, 1))["AAA"].close[-1] == (date(2026, 12, 30), 12.0)


def test_info_pause_is_between_1_and_1_5_seconds():
    yf = FakeYF()
    c, sleeps = client(yf)
    assert c.fetch_info("AAA") == {"quoteType": "EQUITY"}
    assert c.fetch_info("BBB") == {"quoteType": "EQUITY"}
    assert sleeps == [1.25, 1.25] and yf.info_calls == ["AAA", "BBB"]
    for rng in (0.0, 0.999):
        sleeps = []
        YahooClient(yf=yf, sleep=sleeps.append, rng=lambda: rng).fetch_info("AAA")
        assert 1.0 <= sleeps[0] < 1.5


def test_rate_limit_backs_off_60_180_420_then_gives_up():
    yf = FakeYF()
    yf.info_script = [YFRateLimitError(), YFRateLimitError(), YFRateLimitError(),
                      {"quoteType": "EQUITY", "marketCap": 1}]
    c, sleeps = client(yf)
    assert c.fetch_info("AAA")["marketCap"] == 1
    assert sleeps == [1.25, 60, 1.25, 180, 1.25, 420, 1.25]
    assert yf.info_calls == ["AAA"] * 4

    yf = FakeYF()
    yf.info_script = [YFRateLimitError()] * 4
    c, sleeps = client(yf)
    with pytest.raises(RateLimited):
        c.fetch_info("AAA")
    assert [s for s in sleeps if s >= 60] == [60, 180, 420]
    assert yf.info_calls == ["AAA"] * 4


def test_general_error_is_one_ticker_failure_and_15_in_a_row_stop():
    yf = FakeYF()
    yf.info_script = [RuntimeError("404"), {"trailingPegRatio": None}, {"quoteType": "EQUITY"}]
    c, _ = client(yf)
    assert c.fetch_info("AAA") == {}
    assert c.fetch_info("BBB") == {"trailingPegRatio": None}
    assert c.consecutive_failures == 2
    assert c.fetch_info("CCC") == {"quoteType": "EQUITY"}
    assert c.consecutive_failures == 0

    yf.info_script = [RuntimeError("x")] * 20
    for n in range(MAX_CONSECUTIVE_FAILURES - 1):
        assert c.fetch_info(f"T{n}") == {}
    with pytest.raises(RefreshStopped):
        c.fetch_info("LAST")
    assert MAX_CONSECUTIVE_FAILURES == 15


def test_fx_uses_gbp_pairs_and_the_last_bar_before_today():
    yf = FakeYF(never={"GBPXXX=X"})
    c, _ = client(yf)
    got = c.fetch_fx(["USD", "JPY", "GBP", "XXX", "USD"])
    assert sorted(yf.download_calls[0][0]) == ["GBPJPY=X", "GBPUSD=X", "GBPXXX=X"]
    assert got == {"USD": (12.0, date(2026, 12, 30)), "JPY": (12.0, date(2026, 12, 30))}
    early = YahooClient(yf=FakeYF(), sleep=lambda s: None,
                        clock=lambda: datetime(2026, 12, 30, 1, 0, tzinfo=timezone.utc))
    assert early.fetch_fx(["USD"]) == {"USD": (11.0, date(2026, 12, 29))}


def test_quote_states_currency_and_splits():
    yf = FakeYF()
    c, _ = client(yf)
    quote = c.fetch_quote("NXT.L", date(2026, 12, 1))
    assert quote.currency == "GBp"
    assert quote.bars[-1] == (date(2026, 12, 30), 12.0)
    assert quote.splits == [(date(2026, 12, 29), 2.0)]
    symbol, kwargs = yf.history_calls[0]
    assert symbol == "NXT.L" and kwargs["auto_adjust"] is False and kwargs["actions"] is True
    assert kwargs["start"] == "2026-12-01"
    assert c.fetch_quote("BROKEN", date(2026, 12, 1)) is None


# --------------------------------------------------------------------------------- wiki

class Response:
    def __init__(self, status=200, text="<html></html>", payload=None):
        self.status_code, self.text, self.payload = status, text, payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


class WikiSession:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_wiki_retries_with_2_and_5_second_waits():
    session, sleeps = WikiSession([RuntimeError("x"), Response(503), Response(text="ok")]), []
    assert net_wiki.fetch("sp500", session=session, sleep=sleeps.append) == "ok"
    assert sleeps == [2, 5] and len(session.calls) == 3
    url, kwargs = session.calls[0]
    assert url == "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    assert kwargs["timeout"] == 20
    assert kwargs["headers"] == {
        "User-Agent": "TraderScore/1.0 (personal research project; python-requests)"}


def test_wiki_gives_up_after_three_tries():
    session, sleeps = WikiSession([RuntimeError("a"), RuntimeError("b"), Response(500)]), []
    with pytest.raises(RuntimeError):
        net_wiki.fetch("ftse100", session=session, sleep=sleeps.append)
    assert sleeps == [2, 5] and len(session.calls) == 3


def test_every_index_has_a_page():
    for index in config.INDICES:
        assert net_wiki.url_for(index).startswith("https://en.wikipedia.org/wiki/")


# ------------------------------------------------------------------------------- github

class GitHubSession:
    def __init__(self, pages=None):
        self.calls, self.pages = [], list(pages or [])

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return Response(payload=self.pages.pop(0) if self.pages else {})


def test_github_lists_open_issues_by_creator_oldest_first():
    session = GitHubSession([[{"number": n} for n in range(100)], [{"number": 100}]])
    gh = GitHubClient("secret-token", "dstark0011/TraderScore", session=session)
    assert len(gh.list_open_issues("dstark0011")) == 101
    method, url, kwargs = session.calls[0]
    assert (method, url) == ("GET", "https://api.github.com/repos/dstark0011/TraderScore/issues")
    assert kwargs["params"] == {"state": "open", "creator": "dstark0011", "sort": "created",
                                "direction": "asc", "per_page": 100, "page": 1}
    assert session.calls[1][2]["params"]["page"] == 2 and len(session.calls) == 2
    assert kwargs["headers"]["Authorization"] == "Bearer secret-token"
    assert kwargs["timeout"] == 20


def test_github_comment_and_close():
    session = GitHubSession()
    gh = GitHubClient("t", "o/r", session=session)
    gh.comment(12, "hello")
    gh.close(12, "completed")
    gh.close(13, "something odd")
    assert session.calls[0][:2] == ("POST", "https://api.github.com/repos/o/r/issues/12/comments")
    assert session.calls[0][2]["json"] == {"body": "hello"}
    assert session.calls[1][:2] == ("PATCH", "https://api.github.com/repos/o/r/issues/12")
    assert session.calls[1][2]["json"] == {"state": "closed", "state_reason": "completed"}
    assert session.calls[2][2]["json"]["state_reason"] == "not_planned"
