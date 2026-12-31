"""The prices file the page uses to value simulated positions (traderscore/quotes.py)."""
import json
from datetime import date, timedelta

import pytest

from traderscore import config, quotes, store
from traderscore.fx import Rates
from traderscore.markets import PriceFrame

from helpers import LATE, NOW, flat, rates, utc

START = date(2024, 12, 1)


def frame(closes, splits=()):
    return PriceFrame(close=list(closes), adj_close=list(closes), splits=list(splits))


def steady(value=100.0, end=date(2026, 12, 30), special=None):
    return flat(date(2026, 12, 1), end, value, special)


def build(frames, currencies=None, names=None, now=LATE, fx=None):
    names = names or {t: f"{t} name" for t in frames}
    currencies = currencies if currencies is not None else {t: "USD" for t in frames}
    return quotes.build(names, currencies, frames, fx or rates(), now, START)


def rows(out):
    assert out["columns"] == ["ticker", "name", "currency", "close", "date", "flag"]
    return {r[0]: dict(zip(out["columns"], r)) for r in out["rows"]}


def test_schema_and_one_row_per_priced_company():
    out = build({"AAA": frame(steady(123.456789012)), "NXT.L": frame(steady(12345.0))},
                currencies={"AAA": "USD", "NXT.L": "GBp"},
                names={"AAA": "Alpha Inc", "NXT.L": "NEXT plc"})
    assert set(out) == {"schema", "run_date", "generated_at", "fx", "minor_units", "columns",
                        "rows", "splits_from", "splits"}
    assert out["schema"] == 1 and out["run_date"] == "2026-12-31"
    assert out["generated_at"] == "2026-12-31T23:00:00Z" and out["splits_from"] == "2024-12-01"
    assert rows(out) == {
        "AAA": {"ticker": "AAA", "name": "Alpha Inc", "currency": "USD", "close": 123.456789,
                "date": "2026-12-30", "flag": ""},
        "NXT.L": {"ticker": "NXT.L", "name": "NEXT plc", "currency": "GBp", "close": 12345.0,
                  "date": "2026-12-30", "flag": ""}}
    assert [r[0] for r in out["rows"]] == ["AAA", "NXT.L"]            # sorted, so diffs are small
    json.loads(store.dumps(out))                                      # no NaN, valid JSON


def test_rates_carry_their_own_dates_and_pounds_are_left_out():
    out = build({"AAA": frame(steady())},
                fx=Rates({"GBP": 1.0, "USD": 0.8, "JPY": 0.005},
                         {"USD": "2026-12-30", "JPY": "2026-12-24"}))
    assert out["fx"] == {"JPY": [0.005, "2026-12-24"], "USD": [0.8, "2026-12-30"]}


def test_pence_table_is_published_so_the_page_does_not_guess():
    out = build({"AAA": frame(steady())})
    assert out["minor_units"] == {"GBX": ["GBP", 100], "GBp": ["GBP", 100], "ILA": ["ILS", 100],
                                  "ZAc": ["ZAR", 100]}


def test_a_company_without_a_price_or_a_currency_is_left_out():
    out = build({"AAA": frame(steady()), "NOCCY": frame(steady()), "EMPTY": frame([]),
                 "BAD": frame([(date(2026, 12, 30), float("nan")), (date(2026, 12, 29), -4.0)])},
                currencies={"AAA": "USD", "NOCCY": None, "EMPTY": "USD", "BAD": "USD"},
                names={"AAA": "A", "NOCCY": "B", "EMPTY": "C", "BAD": "D", "NOFRAME": "E"})
    assert set(rows(out)) == {"AAA"}


def test_only_listed_companies_are_published():
    out = build({"AAA": frame(steady()), "STRAY": frame(steady())}, names={"AAA": "A"},
                currencies={"AAA": "USD", "STRAY": "USD"})
    assert set(rows(out)) == {"AAA"}


def test_an_incomplete_bar_is_never_the_published_close():
    # 05:40 UTC on the 31st: Tokyo's bar for the 31st is still open, New York's 30th is done.
    tokyo = steady(900.0, end=date(2026, 12, 31), special={date(2026, 12, 31): 950.0})
    out = build({"7203.T": frame(tokyo), "AAA": frame(steady())},
                currencies={"7203.T": "JPY", "AAA": "USD"}, now=NOW)
    got = rows(out)
    assert got["7203.T"]["close"] == 900.0 and got["7203.T"]["date"] == "2026-12-30"
    assert got["AAA"]["date"] == "2026-12-30"
    late = rows(build({"7203.T": frame(tokyo)}, currencies={"7203.T": "JPY"}, now=LATE))
    assert late["7203.T"]["close"] == 950.0 and late["7203.T"]["date"] == "2026-12-31"


@pytest.mark.parametrize("latest, flag", [
    (300.0, ""), (300.01, "suspect"), (33.34, ""), (33.33, "suspect"), (100.0, ""),
])
def test_suspect_flag_is_the_3x_rule_against_the_previous_close(latest, flag):
    closes = steady(100.0, special={date(2026, 12, 30): latest})
    assert rows(build({"AAA": frame(closes)}))["AAA"]["flag"] == flag


def test_a_single_close_has_nothing_to_compare_and_is_accepted():
    assert rows(build({"AAA": frame([(date(2026, 12, 30), 5.0)])}))["AAA"]["flag"] == ""


def test_stale_flag_is_the_10_day_rule():
    assert config.MAX_PRICE_AGE_DAYS == 10
    ten = rows(build({"AAA": frame(steady(end=date(2026, 12, 21)))}))["AAA"]
    eleven = rows(build({"AAA": frame(steady(end=date(2026, 12, 18)))}))["AAA"]
    assert ten["flag"] == "" and ten["date"] == "2026-12-21"
    assert eleven["flag"] == "stale" and eleven["date"] == "2026-12-18"


def test_split_events_inside_the_window_are_published_with_date_and_ratio():
    splits = [(date(2024, 11, 30), 4.0), (date(2024, 12, 1), 3.0), (date(2026, 9, 7), 2.0),
              (date(2026, 12, 31), 0.1), (date(2026, 6, 1), 1.0), (date(2026, 6, 2), 0.0),
              (date(2026, 6, 3), float("nan"))]
    out = build({"AAA": frame(steady(), splits), "BBB": frame(steady())})
    assert out["splits"] == {"AAA": [["2024-12-01", 3.0], ["2026-09-07", 2.0],
                                     ["2026-12-31", 0.1]]}


def test_a_split_is_published_even_when_the_company_has_no_usable_price():
    out = build({"AAA": frame([], [(date(2026, 9, 7), 2.0)])})
    assert out["rows"] == [] and out["splits"] == {"AAA": [["2026-09-07", 2.0]]}


def test_the_download_window_covers_at_least_two_years_of_splits():
    assert config.PRICE_LOOKBACK_DAYS >= 2 * 366
    assert utc(2026, 12, 31).date() - timedelta(days=config.PRICE_LOOKBACK_DAYS) \
        <= date(2024, 12, 31)
