from datetime import date

import pytest

from traderscore.fx import Rates, build_rates, major_to_gbp, to_gbp

from helpers import NOW, rates

D = date(2026, 12, 30)


def test_gbpjpy_is_inverted():
    got = build_rates({"JPY": (200.0, D), "USD": (1.25, D)}, None, NOW)
    assert got.rates["JPY"] == pytest.approx(0.005)
    assert got.rates["USD"] == pytest.approx(0.8)
    assert got.rates["GBP"] == 1.0
    assert got.date == "2026-12-30" and got.usable()


def test_pence_price_divided_but_market_cap_is_not():
    r = rates()
    assert to_gbp(12345.0, "GBp", r) == pytest.approx(123.45)
    assert to_gbp(12345.0, "GBX", r) == pytest.approx(123.45)
    assert to_gbp(123.45, "GBP", r) == pytest.approx(123.45)
    assert major_to_gbp(14.5e9, "GBp", r) == pytest.approx(14.5e9)
    assert major_to_gbp(14.5e9, "GBP", r) == pytest.approx(14.5e9)
    assert to_gbp(100.0, "USD", r) == pytest.approx(80.0)
    assert major_to_gbp(1e9, "USD", r) == pytest.approx(8e8)


def test_unknown_currency_and_missing_values():
    r = rates()
    assert to_gbp(1.0, "XYZ", r) is None
    assert major_to_gbp(1.0, "XYZ", r) is None
    assert to_gbp(None, "USD", r) is None
    assert major_to_gbp(1.0, None, r) is None


def cached(day, usd=0.8):
    return Rates({"GBP": 1.0, "USD": usd}, {"USD": day})


def test_cached_rate_used_at_seven_days_but_not_eight():
    assert build_rates({}, cached("2026-12-24"), NOW).rates.get("USD") == 0.8      # 7 days
    assert "USD" not in build_rates({}, cached("2026-12-23"), NOW).rates           # 8 days
    assert not build_rates({}, cached("2026-12-23"), NOW).usable()


@pytest.mark.parametrize("bad", [0.0, -1.2, None, float("nan"), float("inf"), "1.25", True])
def test_bad_quotes_rejected(bad):
    got = build_rates({"USD": (bad, D)}, cached("2026-12-29"), NOW)
    assert got.rates["USD"] == 0.8 and got.dates["USD"] == "2026-12-29"
    assert "USD" not in build_rates({"USD": (bad, D)}, None, NOW).rates


def test_jump_of_more_than_25_percent_rejected():
    got = build_rates({"USD": (2.0, D)}, cached("2026-12-29"), NOW)     # 0.5 against 0.8
    assert got.rates["USD"] == 0.8
    got = build_rates({"USD": (1.0, D)}, cached("2026-12-29"), NOW)     # 1.0 against 0.8 = +25%
    assert got.rates["USD"] == pytest.approx(1.0)
    got = build_rates({"USD": (0.99, D)}, cached("2026-12-29"), NOW)    # just over +25%
    assert got.rates["USD"] == 0.8


def test_jump_rejected_with_old_cache_leaves_currency_absent():
    got = build_rates({"USD": (2.0, D)}, cached("2026-12-10"), NOW)     # cache 21 days old
    assert "USD" not in got.rates


def test_jump_accepted_when_cache_is_30_days_old():
    got = build_rates({"USD": (2.0, D)}, cached("2026-12-01"), NOW)     # 30 days: no check
    assert got.rates["USD"] == pytest.approx(0.5)


def test_json_round_trip_and_garbage():
    r = build_rates({"JPY": (200.0, D)}, None, NOW)
    again = Rates.from_json(r.to_json())
    assert again.rates == r.rates and again.dates == r.dates
    assert Rates.from_json(None).rates == {"GBP": 1.0}
    assert Rates.from_json({"rates": {"USD": {"rate": -1, "date": "2026-12-30"},
                                      "EUR": {"rate": 0.85, "date": "nonsense"},
                                      "CHF": "x"}}).rates == {"GBP": 1.0}
