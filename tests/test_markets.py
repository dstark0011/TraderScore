from datetime import date

import pytest

from traderscore.markets import drop_incomplete, on_or_before, split_unit, suffix_of

from helpers import NOW, utc


def bars(*days):
    return [(d, float(i + 1)) for i, d in enumerate(days)]


def test_tokyo_bar_for_today_is_dropped_at_0540_utc():
    series = bars(date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31))
    got = drop_incomplete(series, "7203.T", NOW)
    assert [d for d, _ in got] == [date(2026, 12, 29), date(2026, 12, 30)]


@pytest.mark.parametrize("ticker", ["0005.HK", "D05.SI", "BHP.AX"])
def test_other_asian_markets_drop_today_at_0540_utc(ticker):
    series = bars(date(2026, 12, 30), date(2026, 12, 31))
    assert drop_incomplete(series, ticker, NOW) == series[:1]


def test_new_york_previous_close_is_kept():
    series = bars(date(2026, 12, 29), date(2026, 12, 30))
    assert drop_incomplete(series, "AAPL", NOW) == series
    assert drop_incomplete(series, "BRK-B", NOW) == series


def test_new_york_bar_in_market_hours_is_dropped():
    series = bars(date(2026, 12, 29), date(2026, 12, 30))
    assert drop_incomplete(series, "AAPL", utc(2026, 12, 30, 18, 0)) == series[:1]
    assert drop_incomplete(series, "AAPL", utc(2026, 12, 30, 21, 44)) == series[:1]
    assert drop_incomplete(series, "AAPL", utc(2026, 12, 30, 21, 45)) == series


def test_london_winter_and_summer_time():
    winter = bars(date(2026, 1, 14), date(2026, 1, 15))      # GMT: 16:35 + 45 min = 17:20 UTC
    assert drop_incomplete(winter, "NXT.L", utc(2026, 1, 15, 17, 19)) == winter[:1]
    assert drop_incomplete(winter, "NXT.L", utc(2026, 1, 15, 17, 20)) == winter
    summer = bars(date(2026, 7, 14), date(2026, 7, 15))      # BST: 16:20 UTC
    assert drop_incomplete(summer, "NXT.L", utc(2026, 7, 15, 16, 19)) == summer[:1]
    assert drop_incomplete(summer, "NXT.L", utc(2026, 7, 15, 16, 20)) == summer


def test_future_bars_are_dropped():
    series = bars(date(2026, 12, 30), date(2027, 1, 4), date(2027, 1, 5))
    assert drop_incomplete(series, "AAPL", NOW) == series[:1]
    assert drop_incomplete([], "AAPL", NOW) == []


def test_split_unit_is_case_sensitive():
    assert split_unit("GBp") == ("GBP", 100)
    assert split_unit("GBX") == ("GBP", 100)
    assert split_unit("GBP") == ("GBP", 1)
    assert split_unit("ZAc") == ("ZAR", 100)
    assert split_unit("ILA") == ("ILS", 100)
    assert split_unit("USD") == ("USD", 1)
    assert split_unit("ZAR") == ("ZAR", 1)


def test_suffix_of():
    assert suffix_of("NXT.L") == ".L"
    assert suffix_of("AAPL") == ""
    assert suffix_of("BRK-B") == ""
    assert suffix_of("GBPUSD=X") == ""


def test_on_or_before_gap_limit():
    series = [(date(2026, 11, 27), 1.0), (date(2026, 12, 1), 2.0)]
    assert on_or_before(series, date(2026, 12, 1)) == (date(2026, 12, 1), 2.0)
    assert on_or_before(series, date(2026, 11, 30)) == (date(2026, 11, 27), 1.0)
    assert on_or_before(series, date(2026, 12, 11)) == (date(2026, 12, 1), 2.0)
    assert on_or_before(series, date(2026, 12, 12)) is None
    assert on_or_before(series, date(2026, 11, 26)) is None
    assert on_or_before([], date(2026, 12, 1)) is None
    assert on_or_before(series, date(2026, 12, 5), max_gap_days=3) is None
