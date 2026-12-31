import random

import pytest

from traderscore import config
from traderscore.scoring import (normalise_name, percentile, rank_all, screen, total_score)

from helpers import LATE, make_candidate, make_ev, make_rec


def reason(**kw):
    ev = kw.pop("ev", None)
    return screen(make_candidate(ev=ev, **kw), LATE)


def test_passes_by_default():
    assert reason() is None


@pytest.mark.parametrize("kw, expected", [
    (dict(pre_excluded=True), "excluded_financial"),
    (dict(sector="Financial Services"), "excluded_financial"),
    (dict(sector="Real Estate"), "excluded_financial"),
    (dict(industry="REIT - Retail"), "excluded_financial"),
    (dict(industry="Asset Management"), "excluded_financial"),
    (dict(industry="Banks - Regional"), "excluded_financial"),
    (dict(industry="Insurance - Life"), "excluded_financial"),
    (dict(industry="Shell Companies"), "excluded_financial"),
    (dict(qt="ETF"), "not_equity"),
    (dict(qt=None), "not_equity"),
    (dict(at="2026-11-15"), "old_fundamentals"),               # 46 days
    (dict(sector=None), "no_sector"),
    (dict(ccy=None), "no_currency"),
    (dict(fccy=None), "no_currency"),
    (dict(mcap=None), "no_market_cap"),
    (dict(mcap=0), "no_market_cap"),
    (dict(mcap=-1e9), "no_market_cap"),
    (dict(mcap=float("inf")), "no_market_cap"),
    (dict(sector=["x"]), "no_sector"),
    (dict(ccy=5), "no_currency"),
    (dict(ebitda=None), "no_ebitda"),
    (dict(fcf=None), "no_fcf"),
    (dict(debt=None), "no_debt_figure"),
])
def test_record_level_reasons(kw, expected):
    assert reason(**kw) == expected


def test_no_fundamentals():
    c = make_candidate()
    c.rec = None
    assert screen(c, LATE) == "no_fundamentals"
    c.rec = {"at": None, "fail": 2, "fail_at": "2026-12-30"}
    assert screen(c, LATE) == "no_fundamentals"
    c.pre_excluded = True
    assert screen(c, LATE) == "excluded_financial"


def test_fundamentals_exactly_45_days_old_pass():
    assert reason(at="2026-11-16") is None


@pytest.mark.parametrize("ev, expected", [
    (make_ev(reason="no_fx"), "no_fx"),
    (make_ev(reason="stale_price"), "stale_price"),
    (make_ev(reason="price_jump"), "price_jump"),
    (make_ev(reason="unit_mismatch"), "unit_mismatch"),
    (make_ev(reason="price_glitch"), "price_glitch"),
    (make_ev(one_off_income=True), "one_off_income"),
    (make_ev(mcap_gbp=None), "no_market_cap"),
    (make_ev(ebitda_gbp=None), "no_ebitda"),
    (make_ev(fcf_gbp=None), "no_fcf"),
    (make_ev(mcap_gbp=15.1e12), "suspect_data"),
    (make_ev(ebitda_gbp=5e9, rev_gbp=4e9), "suspect_data"),
    (make_ev(out_of_range=3), "suspect_data"),
    (make_ev(mcap_gbp=999_999_999.0), "small_cap"),
    (make_ev(ebitda_gbp=0.0), "negative_ebitda"),
    (make_ev(ebitda_gbp=-1e8), "negative_ebitda"),
    (make_ev(fcf_gbp=0.0), "negative_fcf"),
    (make_ev(fcf_gbp=-1.0), "negative_fcf"),
    (make_ev(net_debt_ebitda=3.0), "high_debt"),
    (make_ev(net_debt_ebitda=7.5), "high_debt"),
])
def test_evaluation_level_reasons(ev, expected):
    assert reason(ev=ev) == expected


def test_no_price_data_is_stale_price():
    c = make_candidate()
    c.ev = None
    assert screen(c, LATE) == "stale_price"


@pytest.mark.parametrize("ev", [
    make_ev(mcap_gbp=1e9),                         # exactly £1bn passes
    make_ev(mcap_gbp=15e12),
    make_ev(net_debt_ebitda=2.999),
    make_ev(net_debt_ebitda=-4.0),                 # net cash passes
    make_ev(out_of_range=2),
    make_ev(rev_gbp=None, ebitda_gbp=5e12),        # revenue unknown: check skipped
    make_ev(ebitda_gbp=4e9, rev_gbp=4e9),
])
def test_boundaries_that_pass(ev):
    assert reason(ev=ev) is None


@pytest.mark.parametrize("kw, ev, expected", [
    (dict(pre_excluded=True, qt="ETF", sector=None), None, "excluded_financial"),
    (dict(sector="Real Estate", qt="ETF"), None, "excluded_financial"),
    (dict(qt="ETF", at="2026-01-01"), None, "not_equity"),
    (dict(at="2026-01-01", sector=None), None, "old_fundamentals"),
    (dict(sector=None, ebitda=None, fccy=None), None, "no_sector"),
    (dict(fccy=None, mcap=None), None, "no_currency"),
    (dict(mcap=None, debt=None), None, "no_market_cap"),
    (dict(ebitda=None, fcf=None), None, "no_ebitda"),
    (dict(fcf=None, debt=None), None, "no_fcf"),
    (dict(debt=None), make_ev(reason="no_fx"), "no_debt_figure"),
    (dict(), make_ev(reason="stale_price", mcap_gbp=None), "stale_price"),
    (dict(), make_ev(mcap_gbp=16e12, ebitda_gbp=-1.0), "suspect_data"),
    (dict(), make_ev(out_of_range=3, mcap_gbp=5e8), "suspect_data"),
    (dict(), make_ev(mcap_gbp=5e8, ebitda_gbp=-1.0, rev_gbp=None), "small_cap"),
    (dict(), make_ev(ebitda_gbp=-1.0, fcf_gbp=-1.0, rev_gbp=None), "negative_ebitda"),
    (dict(), make_ev(fcf_gbp=-1.0, net_debt_ebitda=9.0), "negative_fcf"),
    # Decision A: the hard filters come first, then one-off income, then insufficient data.
    (dict(), make_ev(one_off_income=True, net_debt_ebitda=9.0), "high_debt"),
    (dict(), make_ev(one_off_income=True, mcap_gbp=5e8), "small_cap"),
    (dict(), make_ev(reason="price_glitch", one_off_income=True), "price_glitch"),
])
def test_precedence(kw, ev, expected):
    assert reason(ev=ev, **kw) == expected


def test_percentile_formula():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert percentile(1.0, values) == 0.0
    assert percentile(5.0, values) == 100.0
    assert percentile(3.0, values) == 50.0
    assert percentile(7.0, [7.0]) == 50.0
    tied = [1.0, 2.0, 2.0, 3.0]                    # 100 x (1 + 0.5 x 1) / 3
    assert percentile(2.0, tied) == pytest.approx(50.0)
    assert percentile(2.0, [2.0, 2.0, 2.0]) == pytest.approx(50.0)
    assert percentile(1.0, [1.0, 1.0, 9.0]) == pytest.approx(25.0)
    assert percentile(9.0, [1.0, 1.0, 9.0]) == 100.0


def group(prefix, sector, n, base=0.0, region="US"):
    out = []
    for i in range(n):
        x = base + i
        ev = make_ev(metrics={"roe": 0.01 * x, "roa": 0.005 * x, "op_margin": 0.01 * x,
                              "cash_conv": 0.02 * x, "fcf_yield": 0.001 * x,
                              "earn_yield": 0.001 * x, "ebitda_ev": 0.002 * x,
                              "mom_12_1": 0.01 * x, "mom_6": 0.01 * x},
                     mcap_gbp=2e9 + i * 1e6)
        out.append(make_candidate(f"{prefix}{i:02d}", name=f"{prefix} number {i} Corp",
                                  region=region, ev=ev, sector=sector))
    return out


def test_sector_of_20_ranks_within_itself_and_19_falls_back():
    assert config.MIN_SECTOR_GROUP == 20
    ranked, _ = rank_all(group("A", "Industrials", 20) + group("B", "Energy", 5, base=100), LATE)
    by = {c.ticker: c for c in ranked}
    assert by["A19"].score == 100.0 and by["A19"].peer_group == "sector"
    assert by["A00"].score == 0.0
    assert by["B04"].score == 100.0 and by["B04"].peer_group == "all"
    assert by["B00"].score == pytest.approx(100.0 * 20 / 24, abs=0.05)

    ranked, _ = rank_all(group("A", "Industrials", 19) + group("B", "Energy", 5, base=100), LATE)
    by = {c.ticker: c for c in ranked}
    assert by["A18"].peer_group == "all"
    assert by["A18"].score == pytest.approx(100.0 * 18 / 23, abs=0.05)
    assert ranked[0].ticker == "B04" and ranked[0].rank == 1
    assert [c.rank for c in ranked] == list(range(1, 25))


def three(metrics_for_x):
    low = make_ev(metrics={k: 0.01 for k in config.RANKED_METRICS})
    mid = make_ev(metrics={k: 0.02 for k in config.RANKED_METRICS})
    top = {k: 0.03 for k in config.RANKED_METRICS}
    top.update(metrics_for_x)
    return [make_candidate("LOW", ev=low), make_candidate("MID", ev=mid),
            make_candidate("X", ev=make_ev(metrics=top))]


def test_one_missing_component_scores_neutral_50():
    ranked, unscored = rank_all(three({"cash_conv": None}), LATE)
    x = next(c for c in ranked if c.ticker == "X")
    assert x.flags == ["missing:cash_conv"]
    assert x.pillars == {"quality": pytest.approx(83.3), "value": 100.0, "momentum": 100.0}
    assert x.score == pytest.approx(round(0.4 * 250 / 3 + 35 + 25, 1))
    assert unscored == {}


def test_missing_data_never_helps():
    ranked, _ = rank_all(three({"fcf_yield": None}), LATE)
    low = next(c for c in ranked if c.ticker == "LOW")
    assert low.pillars["value"] == 0.0
    ranked, _ = rank_all(three({}), LATE)
    assert next(c for c in ranked if c.ticker == "X").score == 100.0


def test_returns_component_uses_whichever_of_roe_and_roa_exists():
    ranked, _ = rank_all(three({"roe": None}), LATE)
    x = next(c for c in ranked if c.ticker == "X")
    assert x.flags == [] and x.pillars["quality"] == 100.0
    ranked, _ = rank_all(three({"roe": None, "roa": None}), LATE)
    x = next(c for c in ranked if c.ticker == "X")
    assert x.flags == ["missing:returns"]


@pytest.mark.parametrize("missing", [
    {"cash_conv": None, "op_margin": None},
    {"fcf_yield": None, "ebitda_ev": None},
    {"roe": None, "roa": None, "cash_conv": None},
    {"mom_12_1": None},
    {"mom_6": None},
])
def test_too_much_missing_is_insufficient_data(missing):
    ranked, unscored = rank_all(three(missing), LATE)
    assert unscored == {"X": "insufficient_data"}
    assert [c.ticker for c in ranked] == ["MID", "LOW"]


def test_one_missing_in_each_pillar_is_allowed():
    ranked, unscored = rank_all(three({"op_margin": None, "earn_yield": None}), LATE)
    x = next(c for c in ranked if c.ticker == "X")
    assert sorted(x.flags) == ["missing:earn_yield", "missing:op_margin"] and not unscored


def test_weights():
    assert round(total_score(88.2, 71.5, 64.0), 1) == 76.3
    assert total_score(100, 100, 100) == pytest.approx(100.0)
    assert (config.W_QUALITY, config.W_VALUE, config.W_MOMENTUM) == (0.40, 0.35, 0.25)


def test_normalise_name():
    assert normalise_name("Alphabet Inc. (Class A)") == "alphabet"
    assert normalise_name("Alphabet Inc. (Class C)") == "alphabet"
    assert normalise_name("BHP Group Limited") == "bhp"
    assert normalise_name("BHP Group plc") == "bhp"
    assert normalise_name("Shell plc") == "shell"
    assert normalise_name("Group") == "group"
    assert normalise_name("AT&T Inc.") == "att"


def test_duplicate_listings():
    cands = [make_candidate("GOOGL", name="Alphabet Inc. (Class A)"),
             make_candidate("GOOG", name="Alphabet Inc. (Class C)"),
             make_candidate("BHP.AX", name="BHP Group Limited", region="Asia-Pacific"),
             make_candidate("BHP.L", name="BHP Group plc", region="UK"),
             make_candidate("OTH", name="Other Corp")]
    ranked, unscored = rank_all(cands, LATE)
    assert sorted(c.ticker for c in ranked) == ["BHP.L", "GOOG", "OTH"]
    assert unscored == {"GOOGL": "duplicate_listing", "BHP.AX": "duplicate_listing"}


def test_duplicate_prefers_fewest_missing_flags_and_needs_same_sector():
    weak = make_ev(metrics={"cash_conv": None})
    cands = [make_candidate("AAA.L", name="Twin plc", region="UK", ev=weak),
             make_candidate("AAA", name="Twin Inc", region="US"),
             make_candidate("ZZZ", name="Twin Corp", region="US", sector="Energy")]
    ranked, unscored = rank_all(cands, LATE)
    assert sorted(c.ticker for c in ranked) == ["AAA", "ZZZ"]
    assert unscored == {"AAA.L": "duplicate_listing"}


def test_duplicates_removed_before_percentiles():
    cands = three({}) + [make_candidate("X2", name="X Corp Inc",
                                        ev=make_ev(metrics={k: 0.03 for k in
                                                            config.RANKED_METRICS}))]
    ranked, unscored = rank_all(cands, LATE)
    assert unscored == {"X2": "duplicate_listing"}
    assert {c.ticker: c.score for c in ranked} == {"X": 100.0, "MID": 50.0, "LOW": 0.0}


def test_tie_breaks_market_cap_then_ticker():
    cands = [make_candidate("BBB", ev=make_ev(mcap_gbp=5e9)),
             make_candidate("AAA", ev=make_ev(mcap_gbp=5e9)),
             make_candidate("CCC", ev=make_ev(mcap_gbp=9e9))]
    ranked, _ = rank_all(cands, LATE)
    assert [c.ticker for c in ranked] == ["CCC", "AAA", "BBB"]
    assert [c.rank for c in ranked] == [1, 2, 3]
    assert len({c.score for c in ranked}) == 1


def test_result_is_independent_of_input_order():
    def build():
        cands = group("A", "Industrials", 23) + group("B", "Energy", 9, base=7) \
            + group("C", "Technology", 21, base=3)
        cands.append(make_candidate("BANK", sector="Financial Services"))
        cands.append(make_candidate("DUP", name="A number 3 Inc",
                                    ev=make_ev(metrics={"cash_conv": None})))
        return cands
    first, first_un = rank_all(build(), LATE)
    expected = [(c.ticker, c.rank, c.score, c.pillars, c.peer_group, c.flags) for c in first]
    for seed in range(5):
        cands = build()
        random.Random(seed).shuffle(cands)
        ranked, unscored = rank_all(cands, LATE)
        assert [(c.ticker, c.rank, c.score, c.pillars, c.peer_group, c.flags)
                for c in ranked] == expected
        assert unscored == first_un
    assert first_un == {"BANK": "excluded_financial", "DUP": "duplicate_listing"}


def test_one_off_income_and_price_glitch_are_reported_by_name_not_as_insufficient_data():
    # Decision A. Before, both always ended as the uninformative "insufficient_data".
    one_off = make_candidate("AAA", ev=make_ev(one_off_income=True,
                                               metrics={"roe": None, "roa": None,
                                                        "cash_conv": None, "earn_yield": None}))
    glitch = make_candidate("BBB", ev=make_ev(reason="price_glitch"))
    fine = make_candidate("CCC")
    ranked, unscored = rank_all([one_off, glitch, fine], LATE)
    assert [c.ticker for c in ranked] == ["CCC"]
    assert unscored == {"AAA": "one_off_income", "BBB": "price_glitch"}


def test_a_company_that_breaks_the_screen_is_unscored_and_the_rest_are_ranked():
    class Explodes:
        reason = None

        def __getattr__(self, name):
            raise ZeroDivisionError(name)

    broken = make_candidate("BAD")
    broken.ev = Explodes()
    marked = make_candidate("ERR")
    marked.error = "data_error"
    ranked, unscored = rank_all([broken, marked, make_candidate("AAA"), make_candidate("BBB")],
                                LATE)
    assert [c.ticker for c in ranked] == ["AAA", "BBB"]
    assert unscored == {"BAD": "data_error", "ERR": "data_error"}
