import json
from datetime import date

import pytest

from traderscore import config, portfolio, store
from traderscore.fx import Rates
from traderscore.markets import Quote

from helpers import rates, usd_quote, utc

OPENED = utc(2026, 12, 29, 14, 2)
VALUED = utc(2026, 12, 31, 6, 33)


def pence_quote(price=12345.0, day=date(2026, 12, 28)):
    return Quote("GBp", [(day, price)], [])


def open_usd(pf=None, price=200.0, fx=0.75, now=utc(2026, 11, 2, 10), issue=10,
             day=date(2026, 10, 30)):
    pf = pf if pf is not None else portfolio.empty()
    pos = portfolio.open_position(pf, "ABC", "Example Corp", usd_quote(price, day),
                                  rates(USD=fx), now, issue)
    return pf, pos


def test_pence_position_units():
    pf = portfolio.empty()
    pos = portfolio.open_position(pf, "NXT.L", "NEXT plc", pence_quote(), rates(), OPENED, 12)
    assert pos["units"] == 4.05022276
    assert pos["cost_gbp"] == 500.0 and pos["value_gbp"] == 500.0 and pos["pnl_gbp"] == 0.0
    assert pos["id"] == "NXT.L-12" and pos["currency"] == "GBp" and pos["entry_fx"] == 1.0
    assert pos["entry_price"] == 12345.0 and pos["entry_price_date"] == "2026-12-28"
    assert pos["opened_at"] == "2026-12-29T14:02:00Z" and pos["price_state"] == "ok"
    portfolio.revalue(pos, pence_quote(12600.0, date(2026, 12, 30)), rates(), VALUED)
    assert pos["value_gbp"] == 510.33 and pos["pnl_gbp"] == 10.33
    assert pos["pnl_pct"] == 0.0207
    assert pos["price_effect_gbp"] == 10.33 and pos["fx_effect_gbp"] == 0.0
    assert pos["price_date"] == "2026-12-30"


def test_usd_example_from_the_design():
    pf, pos = open_usd()
    assert pos["units"] == 3.33333333 and pos["entry_fx"] == 0.75
    quote = usd_quote(220.0, date(2026, 12, 14))
    closed, used_mark = portfolio.close_position(pf, "ABC", quote, rates(USD=0.74),
                                                 utc(2026, 12, 15, 9, 10), 11)
    assert not used_mark
    assert closed["proceeds_gbp"] == 542.67 and closed["pnl_gbp"] == 42.67
    assert closed["pnl_pct"] == 0.0853
    assert closed["price_effect_gbp"] == 50.0 and closed["fx_effect_gbp"] == -7.33
    assert closed["exit_price"] == 220.0 and closed["exit_fx"] == 0.74
    assert closed["exit_price_date"] == "2026-12-14" and closed["close_issue"] == 11
    assert closed["closed_at"] == "2026-12-15T09:10:00Z"
    assert pf["open"] == [] and pf["closed"] == [closed]
    assert "price_state" not in closed and "rank" not in closed


def test_opening_uses_the_last_completed_close_not_a_partial_bar():
    quote = Quote("USD", [(date(2026, 12, 29), 100.0), (date(2026, 12, 30), 150.0)], [])
    pf = portfolio.empty()
    pos = portfolio.open_position(pf, "ABC", "X", quote, rates(), utc(2026, 12, 30, 18), 1)
    assert pos["entry_price"] == 100.0 and pos["entry_price_date"] == "2026-12-29"
    assert pos["splits_through"] == "2026-12-30"          # newest raw bar, even if incomplete


def test_open_refused_without_price_or_fx():
    pf = portfolio.empty()
    now = utc(2026, 12, 31, 6)
    assert portfolio.open_position(pf, "ABC", "X", None, rates(), now, 1) is None
    old = usd_quote(100.0, date(2026, 12, 20))                       # 11 days old
    assert portfolio.open_position(pf, "ABC", "X", old, rates(), now, 1) is None
    ok = usd_quote(100.0, date(2026, 12, 21))                        # 10 days old
    assert portfolio.open_position(pf, "ABC", "X", ok, Rates(), now, 1) is None   # no FX
    assert pf["open"] == []
    assert portfolio.open_position(pf, "ABC", "X", ok, rates(), now, 1) is not None


def test_duplicate_is_detectable_and_tracking_again_after_close_is_a_new_position():
    pf, first = open_usd()
    assert portfolio.find_open(pf, "ABC") is first
    portfolio.close_position(pf, "ABC", usd_quote(220.0, date(2026, 12, 14)), rates(USD=0.74),
                             utc(2026, 12, 15, 9, 10), 11)
    assert portfolio.find_open(pf, "ABC") is None
    _, second = open_usd(pf, price=210.0, fx=0.8, now=utc(2026, 12, 20, 10), issue=13,
                         day=date(2026, 12, 18))
    assert second["id"] == "ABC-13" and second["cost_gbp"] == 500.0
    summary = portfolio.finish(pf, utc(2026, 12, 20, 10))["summary"]
    assert summary["contributed"] == 1000.0 and summary["open_count"] == 1
    assert summary["closed_count"] == 1


def test_stale_keeps_last_value_and_never_closes():
    pf, pos = open_usd()
    portfolio.revalue(pos, usd_quote(210.0, date(2026, 11, 3)), rates(USD=0.75),
                      utc(2026, 11, 4, 6))
    value = pos["value_gbp"]
    for n, (quote, fx) in enumerate([(None, rates()), (usd_quote(300.0, date(2026, 11, 3)),
                                                       rates()),
                                     (usd_quote(300.0, date(2026, 12, 30)), Rates())], start=1):
        portfolio.revalue(pos, quote, fx, utc(2026, 12, 31, 6))
        assert pos["price_state"] == "stale" and pos["stale_runs"] == n
        assert pos["value_gbp"] == value and pos["price"] == 210.0
    assert pf["open"] == [pos]
    assert portfolio.finish(pf, VALUED)["summary"]["open_value"] == value
    portfolio.revalue(pos, usd_quote(220.0, date(2026, 12, 30)), rates(USD=0.75),
                      utc(2026, 12, 31, 6))
    assert pos["price_state"] == "ok" and pos["stale_runs"] == 0 and pos["price"] == 220.0


def test_market_holiday_is_not_stale():
    pf, pos = open_usd(day=date(2026, 12, 24), now=utc(2026, 12, 25, 6))
    portfolio.revalue(pos, usd_quote(200.0, date(2026, 12, 24)), rates(USD=0.75),
                      utc(2026, 12, 29, 6))
    assert pos["price_state"] == "ok" and pos["stale_runs"] == 0
    assert pos["price_date"] == "2026-12-24"


def test_suspect_price_accepted_on_third_run():
    pf, pos = open_usd()
    now = utc(2026, 11, 5, 6)
    jump = usd_quote(900.0, date(2026, 11, 4))
    portfolio.revalue(pos, jump, rates(USD=0.75), now)
    assert (pos["price_state"], pos["suspect_runs"], pos["price"]) == ("suspect", 1, 200.0)
    assert pos["value_gbp"] == 500.0
    portfolio.revalue(pos, jump, rates(USD=0.75), now)
    assert (pos["price_state"], pos["suspect_runs"], pos["price"]) == ("suspect", 2, 200.0)
    portfolio.revalue(pos, jump, rates(USD=0.75), now)
    assert (pos["price_state"], pos["suspect_runs"], pos["price"]) == ("ok", 0, 900.0)
    assert pos["value_gbp"] == 2250.0


def test_suspect_run_count_resets_when_the_price_returns():
    pf, pos = open_usd()
    now = utc(2026, 11, 5, 6)
    portfolio.revalue(pos, usd_quote(50.0, date(2026, 11, 4)), rates(USD=0.75), now)
    assert pos["price_state"] == "suspect"
    portfolio.revalue(pos, usd_quote(205.0, date(2026, 11, 4)), rates(USD=0.75), now)
    assert (pos["price_state"], pos["suspect_runs"], pos["price"]) == ("ok", 0, 205.0)
    assert 600.0 / 200.0 == config.GLITCH_RATIO
    portfolio.revalue(pos, usd_quote(615.0, date(2026, 11, 4)), rates(USD=0.75), now)
    assert pos["price_state"] == "ok"                     # exactly 3x is not suspect


def test_two_for_one_split():
    pf, pos = open_usd(price=200.0, fx=0.75)
    split = usd_quote(100.0, date(2026, 11, 10), splits=[(date(2026, 11, 9), 2.0)])
    portfolio.revalue(pos, split, rates(USD=0.75), utc(2026, 11, 11, 6))
    assert pos["units"] == pytest.approx(6.66666666) and pos["entry_price"] == 100.0
    assert pos["value_gbp"] == 500.0 and pos["pnl_gbp"] == 0.0
    assert pos["price_state"] == "ok" and pos["price"] == 100.0
    assert pos["splits"] == [{"date": "2026-11-09", "ratio": 2.0}]
    assert pos["splits_through"] == "2026-11-10"
    portfolio.revalue(pos, split, rates(USD=0.75), utc(2026, 11, 12, 6))      # not applied twice
    assert pos["units"] == pytest.approx(6.66666666) and len(pos["splits"]) == 1
    closed, _ = portfolio.close_position(pf, "ABC", split, rates(USD=0.75),
                                         utc(2026, 11, 12, 6), 99)
    assert closed["splits"] == [{"date": "2026-11-09", "ratio": 2.0}]
    assert closed["proceeds_gbp"] == 500.0 and closed["price_effect_gbp"] == 0.0


def test_split_on_an_incomplete_bar():
    today = date(2026, 11, 10)
    during_hours = utc(2026, 11, 10, 18)
    # Existing position: Yahoo already shows restated closes and today's partial bar.
    pf, pos = open_usd(price=200.0, fx=0.75)
    quote = Quote("USD", [(date(2026, 11, 9), 100.0), (today, 101.0)], [(today, 2.0)])
    portfolio.revalue(pos, quote, rates(USD=0.75), during_hours)
    assert pos["units"] == pytest.approx(6.66666666) and pos["entry_price"] == 100.0
    assert pos["price"] == 100.0 and pos["price_date"] == "2026-11-09"
    assert pos["value_gbp"] == 500.0 and pos["splits_through"] == "2026-11-10"
    # New position opened the same afternoon: the split is already in its entry price.
    pf2 = portfolio.empty()
    new = portfolio.open_position(pf2, "ABC", "X", quote, rates(USD=0.75), during_hours, 20)
    assert new["entry_price"] == 100.0 and new["splits_through"] == "2026-11-10"
    after = Quote("USD", quote.bars + [(date(2026, 11, 11), 102.0)], [(today, 2.0)])
    portfolio.revalue(new, after, rates(USD=0.75), utc(2026, 11, 12, 6))
    assert new["units"] == pytest.approx(6.66666667) and new["splits"] == []
    assert new["price"] == 102.0


def test_dropped_ticker_is_still_valued():
    pf, pos = open_usd()
    portfolio.set_standing(pos, True, (3, 71.2))
    assert (pos["in_universe"], pos["rank"], pos["score"]) == (True, 3, 71.2)
    portfolio.set_standing(pos, False, (3, 71.2))
    portfolio.revalue(pos, usd_quote(220.0, date(2026, 11, 3)), rates(USD=0.75),
                      utc(2026, 11, 4, 6))
    assert (pos["in_universe"], pos["rank"], pos["score"]) == (False, None, None)
    assert pos["value_gbp"] == 550.0 and pos["price_state"] == "ok"
    portfolio.set_standing(pos, True, None)
    assert (pos["in_universe"], pos["rank"], pos["score"]) == (True, None, None)


def test_close_without_a_price_uses_the_last_mark():
    pf, pos = open_usd()
    portfolio.revalue(pos, usd_quote(210.0, date(2026, 11, 3)), rates(USD=0.76),
                      utc(2026, 11, 4, 6))
    closed, used_mark = portfolio.close_position(pf, "ABC", None, Rates(),
                                                 utc(2026, 12, 15, 9), 11)
    assert used_mark
    assert closed["exit_price"] == 210.0 and closed["exit_fx"] == 0.76
    assert closed["exit_price_date"] == "2026-11-03"
    assert closed["proceeds_gbp"] == 532.0
    assert portfolio.close_position(pf, "ABC", None, Rates(), utc(2026, 12, 15, 9), 12) is None


def test_totals_are_the_sums_of_the_displayed_position_figures():
    pf, _ = open_usd()
    portfolio.close_position(pf, "ABC", usd_quote(220.0, date(2026, 12, 14)), rates(USD=0.74),
                             utc(2026, 12, 15, 9, 10), 11)
    pos = portfolio.open_position(pf, "NXT.L", "NEXT plc", pence_quote(), rates(), OPENED, 12)
    portfolio.revalue(pos, pence_quote(12600.0, date(2026, 12, 30)), rates(), VALUED)
    summary = portfolio.finish(pf, VALUED)["summary"]
    assert summary == {"open_count": 1, "closed_count": 1, "contributed": 1000.0,
                       "open_value": 510.33, "closed_proceeds": 542.67,
                       "total_value": 1053.0,           # 510.33 + 542.67, as shown on screen
                       "pnl": 53.0, "pnl_pct": 0.053, "realised": 42.67, "unrealised": 10.33}
    assert summary["open_value"] == sum(p["value_gbp"] for p in pf["open"])
    assert summary["closed_proceeds"] == sum(p["proceeds_gbp"] for p in pf["closed"])
    assert pf["updated_at"] == "2026-12-31T06:33:00Z" and pf["stake_gbp"] == 500.0


def test_empty_portfolio_totals():
    pf = portfolio.finish(portfolio.empty(), VALUED)
    assert pf["summary"]["pnl_pct"] is None and pf["summary"]["total_value"] == 0.0
    hist = portfolio.upsert_history(portfolio.empty_history(), pf, VALUED)
    assert hist["rows"] == []


def test_history_upsert():
    pf, pos = open_usd()
    hist = portfolio.empty_history()
    portfolio.finish(pf, utc(2026, 12, 30, 6))
    portfolio.upsert_history(hist, pf, utc(2026, 12, 30, 6))
    portfolio.revalue(pos, usd_quote(220.0, date(2026, 12, 29)), rates(USD=0.75),
                      utc(2026, 12, 30, 15))
    portfolio.finish(pf, utc(2026, 12, 30, 15))
    portfolio.upsert_history(hist, pf, utc(2026, 12, 30, 15))
    assert hist["rows"] == [["2026-12-30", 550.0, 500.0, 1]]
    portfolio.upsert_history(hist, pf, utc(2026, 12, 31, 6))
    assert hist["rows"] == [["2026-12-30", 550.0, 500.0, 1], ["2026-12-31", 550.0, 500.0, 1]]
    assert hist["columns"] == ["date", "total_value", "contributed", "open_count"]


def test_handled_issues_keep_the_last_500():
    pf = portfolio.empty()
    for n in range(1, 520):
        portfolio.mark_handled(pf, n)
    portfolio.mark_handled(pf, 519)
    portfolio.finish(pf, VALUED)
    assert len(pf["handled_issues"]) == 500 and pf["handled_issues"][-1] == 519
    assert pf["handled_issues"][0] == 20


def test_corrupt_portfolio_file_raises(tmp_path):
    bad = tmp_path / "portfolio.json"
    bad.write_text('{"open": [', encoding="utf-8")
    with pytest.raises(store.CorruptFile):
        store.load(bad, None)
    bad_history = tmp_path / "portfolio_history.json"
    bad_history.write_text("not json", encoding="utf-8")
    with pytest.raises(store.CorruptFile):
        store.load(bad_history, None)
    cache = tmp_path / "fundamentals.json"
    cache.write_text("{broken", encoding="utf-8")
    assert store.load(cache, {"d": 1}) == {"d": 1}
    assert store.load(tmp_path / "missing.json", 5) == 5


@pytest.mark.parametrize("bad", [[], {"open": []}, {"open": {}, "closed": [], "handled_issues": []},
                                 {"open": ["x"], "closed": [], "handled_issues": []},
                                 {"open": [{"ticker": "A"}], "closed": [], "handled_issues": []}])
def test_wrong_structure_raises(bad):
    with pytest.raises(portfolio.CorruptPortfolio):
        portfolio.validate(bad)
    portfolio.validate(portfolio.empty(), portfolio.empty_history())
    with pytest.raises(portfolio.CorruptPortfolio):
        portfolio.validate(portfolio.empty(), {"rows": 3})


def test_store_round_trip_and_line_format(tmp_path):
    path = tmp_path / "deep" / "fundamentals.json"
    data = {"BBB": {"mcap": 1.5, "name": "B"}, "AAA": {"name": "Ä plc", "x": None}}
    store.save_lines(path, data)
    text = path.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "{" and text.splitlines()[-1] == "}"
    assert len(text.splitlines()) == 4 and text.splitlines()[1].startswith('"AAA":')
    assert json.loads(text) == data
    store.save_lines(path, {})
    assert json.loads(path.read_text()) == {}
    with pytest.raises(ValueError):
        store.save(tmp_path / "x.json", {"v": float("nan")})
    assert not (tmp_path / "x.json").exists()
    assert not [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]
    store.save(tmp_path / "x.json", {"b": 1, "a": "é"})
    assert (tmp_path / "x.json").read_text(encoding="utf-8") == '{"a":"é","b":1}\n'


def cents(x):
    return round(x * 100)


def test_every_displayed_total_adds_up_to_the_penny():
    """Defect 5: price effect + currency effect = profit, and the summary = sum of its parts."""
    import random
    rng = random.Random(11)
    for _ in range(300):
        pf = portfolio.empty()
        now = utc(2026, 6, 1)
        for n in range(rng.randint(1, 6)):
            ticker = f"T{n}"
            entry = rng.uniform(1, 900)
            portfolio.open_position(pf, ticker, ticker, usd_quote(entry, date(2026, 5, 29)),
                                    rates(USD=rng.uniform(0.7, 0.9)), now, n + 1)
            later = usd_quote(entry * rng.uniform(0.4, 2.9), date(2026, 6, 10))
            fx = rates(USD=rng.uniform(0.7, 0.9))
            if rng.random() < 0.4:
                portfolio.close_position(pf, ticker, later, fx, utc(2026, 6, 11), 100 + n)
            else:
                portfolio.revalue(pf["open"][-1], later, fx, utc(2026, 6, 11))
        s = portfolio.finish(pf, utc(2026, 6, 11))["summary"]
        for pos in pf["open"] + pf["closed"]:
            value = pos.get("value_gbp", pos.get("proceeds_gbp"))
            assert cents(pos["price_effect_gbp"]) + cents(pos["fx_effect_gbp"]) == \
                cents(pos["pnl_gbp"])
            assert cents(value) - cents(pos["cost_gbp"]) == cents(pos["pnl_gbp"])
        assert cents(s["open_value"]) == sum(cents(p["value_gbp"]) for p in pf["open"])
        assert cents(s["closed_proceeds"]) == sum(cents(p["proceeds_gbp"]) for p in pf["closed"])
        assert cents(s["open_value"]) + cents(s["closed_proceeds"]) == cents(s["total_value"])
        assert cents(s["total_value"]) - cents(s["contributed"]) == cents(s["pnl"])
        assert cents(s["realised"]) + cents(s["unrealised"]) == cents(s["pnl"])
        assert cents(s["pnl"]) == sum(cents(p["pnl_gbp"]) for p in pf["open"] + pf["closed"])


def test_design_example_is_internally_consistent():
    """The portfolio.json example in DESIGN.md section 3: 510.33 + 542.67 = 1053.00."""
    pf, _ = open_usd()
    portfolio.close_position(pf, "ABC", usd_quote(220.0, date(2026, 12, 14)), rates(USD=0.74),
                             utc(2026, 12, 15, 9, 10), 11)
    pos = portfolio.open_position(pf, "NXT.L", "NEXT plc", pence_quote(), rates(), OPENED, 12)
    portfolio.revalue(pos, pence_quote(12600.0, date(2026, 12, 30)), rates(), VALUED)
    s = portfolio.finish(pf, VALUED)["summary"]
    assert (s["open_value"], s["closed_proceeds"], s["total_value"]) == (510.33, 542.67, 1053.0)
    assert (s["pnl"], s["realised"], s["unrealised"], s["pnl_pct"]) == (53.0, 42.67, 10.33, 0.053)


@pytest.mark.parametrize("previous, latest, suspect", [
    (100.0, 100.0, False), (100.0, 300.0, False), (100.0, 300.01, True),
    (300.0, 100.0, False), (300.03, 100.0, True), (100.0, 0.5, True),
])
def test_entry_price_is_compared_with_the_close_before_it(previous, latest, suspect):
    """Decision B: the 3x rule that guards closes also guards the entry price."""
    quote = Quote("USD", [(date(2026, 12, 28), 90.0), (date(2026, 12, 29), previous),
                          (date(2026, 12, 30), latest)], [])
    assert portfolio.entry_price_suspect(quote, "ABC", utc(2026, 12, 31, 6)) is suspect


def test_entry_price_check_ignores_a_partial_bar_and_accepts_when_nothing_to_compare():
    now = utc(2026, 12, 30, 15)                      # New York is still open on the 30th
    quote = Quote("USD", [(date(2026, 12, 28), 100.0), (date(2026, 12, 29), 101.0),
                          (date(2026, 12, 30), 900.0)], [])
    assert portfolio.entry_price_suspect(quote, "ABC", now) is False
    assert portfolio.entry_price_suspect(Quote("USD", [(date(2026, 12, 29), 5.0)], []), "ABC",
                                         now) is False
    assert portfolio.entry_price_suspect(None, "ABC", now) is False


def test_older_portfolio_file_without_the_new_fields_is_accepted():
    pf = portfolio.empty()
    del pf["rejected_issues"], pf["issues_status"]
    portfolio.validate(pf)
    assert pf["rejected_issues"] == {} and pf["issues_status"]["ok"] is True
    pf["handled_issues"] = [1, "2"]
    with pytest.raises(portfolio.CorruptPortfolio):
        portfolio.validate(pf)


def test_rejected_results_are_kept_only_for_handled_issues():
    pf = portfolio.empty()
    for n in range(1, config.HANDLED_ISSUES_KEPT + 3):
        portfolio.mark_handled(pf, n, {"outcome": "duplicate", "ticker": "ABC"})
    portfolio.finish(pf, VALUED)
    assert len(pf["handled_issues"]) == config.HANDLED_ISSUES_KEPT
    assert sorted(pf["rejected_issues"], key=int) == [
        str(n) for n in pf["handled_issues"][-config.REJECTED_RESULTS_KEPT:]]
