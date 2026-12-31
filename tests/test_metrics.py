from datetime import date, timedelta

import pytest

from traderscore import config
from traderscore.markets import PriceFrame
from traderscore.metrics import (Evaluation, _bounded, current_mcap_gbp, evaluate, momentum,
                                 months_before)

from helpers import LATE, flat, make_rec, rates

START, END = date(2025, 11, 14), date(2026, 12, 31)


def frame(value=100.0, special=None, end=END):
    series = flat(START, end, value, special)
    return PriceFrame(close=list(series), adj_close=list(series))


def run(rec=None, fr=None, ticker="AAA", **over):
    return evaluate(make_rec(**over) if rec is None else rec, fr or frame(), rates(), ticker,
                    LATE)


def test_hkd_price_with_cny_statements():
    ev = run(ticker="0700.HK", ccy="HKD", fccy="CNY", mcap=1e11, shares=1e9, px=100.0,
             fcf=5e9, ni=4e9, ebitda=8e9, debt=1e10, cash=2e10, rev=3e10)
    assert ev.reason is None
    assert ev.mcap_gbp == pytest.approx(1e10)                      # HKD 0.1
    assert ev.fcf_gbp == pytest.approx(5.5e8)                      # CNY 0.11
    assert ev.metrics["fcf_yield"] == pytest.approx(0.055)
    assert ev.metrics["earn_yield"] == pytest.approx(0.044)
    assert ev.metrics["ebitda_ev"] == pytest.approx(8.8e8 / (1e10 + 1.1e9 - 2.2e9))
    assert ev.metrics["net_debt_ebitda"] == pytest.approx((1.1e9 - 2.2e9) / 8.8e8)


def test_pence_price_with_usd_statements():
    ev = run(ticker="XYZ.L", ccy="GBp", fccy="USD", mcap=1e10, shares=1e9, px=1000.0,
             fcf=1e9, ni=8e8, ebitda=2e9, debt=0.0, cash=0.0, rev=9e9,
             fr=frame(1000.0))
    assert ev.reason is None                                       # unit check passes
    assert ev.mcap_gbp == pytest.approx(1e10)                      # pounds, not divided by 100
    assert ev.fcf_gbp == pytest.approx(8e8)
    assert ev.metrics["fcf_yield"] == pytest.approx(0.08)
    assert ev.price == 1000.0 and ev.price_date == "2026-12-31"


def test_market_cap_is_rolled_forward():
    closes = flat(START, END, 100.0, {date(2026, 12, 31): 110.0})
    rec = make_rec(px_date="2026-12-30", mcap=10e9)
    assert current_mcap_gbp(rec, closes, rates()) == pytest.approx(10e9 * 1.1 * 0.8)
    # px_date on a weekend falls back to the Friday bar
    rec = make_rec(px_date="2026-12-27", mcap=10e9)
    assert current_mcap_gbp(rec, closes, rates()) == pytest.approx(10e9 * 1.1 * 0.8)


def test_split_since_fetch_does_not_change_market_cap():
    # Fetched at 100 before a 2:1 split; Yahoo has since restated every close to 50.
    rec = make_rec(px=100.0, px_date="2026-12-23", mcap=10e9, shares=100e6)
    ev = run(rec=rec, fr=frame(50.0))
    assert ev.reason is None
    assert ev.mcap_gbp == pytest.approx(8e9)


def test_price_jump_and_missing_base():
    closes = flat(START, END, 100.0, {date(2026, 12, 31): 501.0})
    assert current_mcap_gbp(make_rec(), closes, rates()) is None
    ev = run(fr=PriceFrame(close=closes, adj_close=flat(START, END)))
    assert ev.reason == "price_jump"
    closes = flat(START, END, 100.0, {date(2026, 12, 31): 19.0})
    assert current_mcap_gbp(make_rec(), closes, rates()) is None
    assert current_mcap_gbp(make_rec(), [], rates()) is None
    assert current_mcap_gbp(make_rec(px_date=None), flat(START, END), rates()) is None


def test_unit_mismatch():
    assert run(mcap=10e9, shares=100e6, px=1.0).reason == "unit_mismatch"       # ratio 100
    assert run(mcap=10e9, shares=100e6, px=6000.0).reason == "unit_mismatch"    # ratio 0.0167
    assert run(mcap=10e9, shares=100e6, px=2.0).reason is None                  # ratio 50
    assert run(mcap=10e9, shares=None, px=1.0).reason is None                   # check skipped
    assert run(mcap=10e9, shares=100e6, px=None).reason is None
    # pence quoted against a pound market cap is fine; forgetting the division is not
    assert run(ticker="X.L", ccy="GBp", mcap=1e10, shares=1e9, px=1000.0,
               fr=frame(1000.0)).reason is None


def test_no_fx():
    assert run(ccy="XXX").reason == "no_fx"
    assert run(fccy="XXX").reason == "no_fx"


def test_enterprise_value_not_positive():
    ev = run(mcap=1e10, shares=None, debt=0.0, cash=2e10)
    assert ev.metrics["ebitda_ev"] is None and ev.out_of_range == 0
    assert ev.metrics["net_debt_ebitda"] < 0


def test_net_income_not_positive():
    ev = run(ni=-1e8)
    assert ev.metrics["cash_conv"] is None
    assert ev.metrics["earn_yield"] == pytest.approx(-1e8 * 0.8 / 8e9)
    assert run(ni=0.0).metrics["cash_conv"] is None
    ev = run(ni=None)
    assert ev.metrics["cash_conv"] is None and ev.metrics["earn_yield"] is None


def test_missing_cash_is_zero():
    ev = run(cash=None, debt=2e9, ebitda=1e9)
    assert ev.metrics["net_debt_ebitda"] == pytest.approx(2.0)


def test_one_off_income():
    ev = run(ni=1.2e9, ebitda=1e9)
    assert ev.one_off_income and ev.reason is None and ev.flags == []
    assert not run(ni=1e9, ebitda=1e9).one_off_income           # equal is not above
    assert not run(ni=None, ebitda=1e9).one_off_income


def test_one_off_cash():
    ev = run(fcf=1.6e9, ebitda=1e9, ni=9e8)
    assert ev.flags == ["one_off_cash"]
    assert ev.metrics["fcf_yield"] is None and ev.metrics["cash_conv"] is None
    assert ev.metrics["earn_yield"] is not None
    assert run(fcf=1.5e9, ebitda=1e9, ni=9e8).flags == []          # exactly 1.5x is allowed


@pytest.mark.parametrize("name, inside, outside", [
    ("roe", -1.0, -1.0001), ("roe", 2.0, 2.0001),
    ("roa", -0.5, -0.5001), ("roa", 0.6, 0.6001),
    ("op_margin", -1.0, -1.0001), ("op_margin", 0.9, 0.9001),
    ("cash_conv", 0.0, -0.0001), ("cash_conv", 5.0, 5.0001),
    ("fcf_yield", 0.35, 0.3501),
    ("earn_yield", -1.0, -1.0001), ("earn_yield", 0.35, 0.3501),
    ("ebitda_ev", 0.60, 0.6001),
    ("mom_12_1", -0.95, -0.9501), ("mom_12_1", 10.0, 10.0001),
    ("mom_6", -0.95, -0.9501), ("mom_6", 10.0, 10.0001),
])
def test_bounds_just_inside_and_outside(name, inside, outside):
    ev = Evaluation()
    assert _bounded(name, inside, ev) == inside and ev.out_of_range == 0
    assert _bounded(name, outside, ev) is None and ev.out_of_range == 1
    assert _bounded(name, None, ev) is None and ev.out_of_range == 1


def test_bounds_through_evaluate_and_cash_conversion_cap():
    ev = run(roe=2.5, roa=0.7, opm=0.95)
    assert ev.out_of_range == 3
    assert ev.metrics["roe"] is None and ev.metrics["roa"] is None
    assert run(fcf=9e8, ni=3e8, ebitda=2e9).metrics["cash_conv"] == 2.0      # 3.0 capped
    ev = run(fcf=9e8, ni=1.5e8, ebitda=2e9)                                  # 6.0 is out of range
    assert ev.metrics["cash_conv"] is None and ev.out_of_range == 1


def test_months_before_clamps_to_month_end():
    assert months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert months_before(date(2024, 3, 31), 1) == date(2024, 2, 29)
    assert months_before(date(2026, 12, 31), 6) == date(2026, 6, 30)
    assert months_before(date(2026, 12, 31), 12) == date(2025, 12, 31)
    assert months_before(date(2026, 1, 15), 1) == date(2025, 12, 15)
    assert months_before(date(2026, 12, 31), 13) == date(2025, 11, 30)


def test_momentum_on_month_ends():
    adj = flat(START, END, 100.0, {date(2025, 12, 31): 50.0, date(2026, 11, 30): 80.0,
                                   date(2026, 6, 30): 125.0})
    got = momentum(adj, LATE)
    assert got.mom_12_1 == pytest.approx(80.0 / 50.0 - 1)
    assert got.mom_6 == pytest.approx(100.0 / 125.0 - 1)
    assert not got.stale and not got.glitch and got.last_date == END


def test_momentum_uses_the_previous_bar_when_the_date_has_none():
    from helpers import utc
    now = utc(2027, 2, 27, 23)
    end = date(2027, 2, 26)                              # a Friday; t-12m is Thu 26 Feb 2026
    adj = flat(START, end, 100.0, {date(2026, 2, 25): 50.0})
    assert momentum(adj, now).mom_12_1 == pytest.approx(0.0)
    holiday = [bar for bar in adj if bar[0] != date(2026, 2, 26)]
    assert momentum(holiday, now).mom_12_1 == pytest.approx(1.0)      # uses the 25 Feb bar


def test_momentum_glitch():
    adj = flat(START, END, 100.0, {date(2026, 8, 3): 400.0})
    got = momentum(adj, LATE)
    assert got.glitch and got.mom_12_1 is None and got.mom_6 is None
    ev = run(fr=PriceFrame(close=flat(START, END), adj_close=adj))
    assert ev.reason == "price_glitch" and ev.flags == []
    adj = flat(START, END, 100.0, {date(2026, 8, 3): 30.0})
    assert momentum(adj, LATE).glitch
    adj = flat(START, END, 100.0, {date(2026, 8, 3): 290.0})
    assert not momentum(adj, LATE).glitch


def test_short_history():
    adj = flat(date(2026, 5, 1), END)
    got = momentum(adj, LATE)
    assert got.mom_12_1 is None and got.mom_6 == pytest.approx(0.0)
    assert momentum(flat(date(2026, 9, 1), END), LATE).mom_6 is None


def test_stale_price():
    ten = LATE.date() - timedelta(days=10)
    eleven = LATE.date() - timedelta(days=11)
    assert not momentum([(d, v) for d, v in flat(START, END) if d <= ten], LATE).stale
    assert momentum([(d, v) for d, v in flat(START, END) if d <= eleven], LATE).stale
    assert momentum([], LATE).stale
    assert run(fr=frame(end=date(2026, 12, 18))).reason == "stale_price"
    assert evaluate(make_rec(), None, rates(), "AAA", LATE).reason == "stale_price"
    assert config.MAX_PRICE_AGE_DAYS == 10


# ---- one bad figure must never raise (defect 1) ---------------------------------------------

@pytest.mark.parametrize("mcap", [0, 0.0, -5e9, float("nan"), float("inf"), "Infinity", "abc",
                                  None, True, [], {}])
def test_market_cap_that_is_not_a_positive_number_is_no_market_cap(mcap):
    ev = run(mcap=mcap)
    assert ev.reason == "no_market_cap" and ev.metrics == {}
    assert current_mcap_gbp(make_rec(mcap=mcap), flat(START, END), rates()) is None


BAD = [0, -1.0, float("nan"), float("inf"), float("-inf"), "Infinity", "", "abc", None, True,
       [], {}, 1e308, -1e308]


@pytest.mark.parametrize("key", ["mcap", "shares", "px", "rev", "ebitda", "fcf", "ni", "debt",
                                 "cash", "roe", "roa", "opm", "px_date", "ccy", "fccy"])
@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_no_single_bad_field_raises_or_leaks_a_non_finite_number(key, bad):
    ev = run(**{key: bad})
    assert ev.reason is None or isinstance(ev.reason, str)
    numbers = list(ev.metrics.values()) + [ev.mcap_gbp, ev.net_debt_ebitda]
    for value in numbers:
        assert value is None or (isinstance(value, float) and value == value
                                 and abs(value) != float("inf")), (key, bad, value)


@pytest.mark.parametrize("bad", [0.0, -3.0, float("nan"), float("inf"), None])
def test_bad_bars_in_a_price_series_are_ignored_not_divided_by(bad):
    special = {date(2026, 6, 30): bad, date(2025, 12, 31): bad, date(2026, 12, 30): bad}
    series = flat(START, END, 100.0, special)
    ev = evaluate(make_rec(), PriceFrame(close=list(series), adj_close=list(series)), rates(),
                  "AAA", LATE)
    assert ev.reason is None and ev.metrics["mom_6"] == pytest.approx(0.0)
    all_bad = [(d, bad) for d, _ in series]
    ev = evaluate(make_rec(), PriceFrame(close=all_bad, adj_close=all_bad), rates(), "AAA", LATE)
    assert ev.reason == "stale_price"


def test_zero_or_missing_exchange_rate_is_no_fx_not_a_crash():
    assert evaluate(make_rec(), frame(), rates(USD=0.0), "AAA", LATE).reason == "no_fx"
    assert evaluate(make_rec(), frame(), rates(USD=float("nan")), "AAA", LATE).reason == "no_fx"
    assert evaluate(make_rec(ccy=5, fccy=[]), frame(), rates(), "AAA", LATE).reason == \
        "no_currency"


def test_non_finite_values_are_out_of_range():
    ev = Evaluation()
    assert _bounded("fcf_yield", float("-inf"), ev) is None
    assert _bounded("mom_6", float("nan"), ev) is None
    assert ev.out_of_range == 2
