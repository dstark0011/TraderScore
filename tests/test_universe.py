from datetime import datetime, timezone

from traderscore import config
from traderscore.parsers import Constituent, parse_ftse100, parse_stoxx600
from traderscore.universe import is_pre_excluded, merge_universe

from helpers import fixture

NOW = datetime(2026, 12, 31, 5, 40, tzinfo=timezone.utc)


def sti(n, sector=None):
    return [Constituent(f"S{i:02d}.SI", f"Company {i}", "Asia-Pacific", "sti", sector)
            for i in range(n)]


def cache_with(index, members, fetched="2026-12-20"):
    return {"schema": 1, "indices": {index: {"fetched": fetched, "members": [
        {"ticker": c.ticker, "name": c.name, "wiki_sector": c.wiki_sector} for c in members]}}}


def test_accepted_when_count_in_range():
    uni = merge_universe({"sti": sti(30)}, {}, NOW)
    assert uni.indices["sti"] == {"source": "live", "date": "2026-12-31", "count": 30}
    assert len(uni.members) == 30 and uni.changed
    assert uni.cache["indices"]["sti"]["fetched"] == "2026-12-31"
    assert uni.members["S00.SI"].region == "Asia-Pacific"


def test_unchanged_members_do_not_rewrite():
    cached = cache_with("sti", sti(30))
    uni = merge_universe({"sti": sti(30)}, cached, NOW)
    assert not uni.changed
    assert uni.cache["indices"]["sti"]["fetched"] == "2026-12-20"
    assert uni.indices["sti"]["source"] == "live"


def test_count_out_of_range_uses_cache():
    cached = cache_with("sti", sti(29))
    uni = merge_universe({"sti": sti(5)}, cached, NOW)
    assert uni.indices["sti"] == {"source": "cached", "date": "2026-12-20", "count": 29}
    assert len(uni.members) == 29 and not uni.changed


def test_exception_uses_cache():
    cached = cache_with("sti", sti(31))
    uni = merge_universe({"sti": RuntimeError("boom")}, cached, NOW)
    assert uni.indices["sti"]["source"] == "cached"
    assert len(uni.members) == 31


def test_no_cache_is_missing_and_run_continues():
    uni = merge_universe({"sti": RuntimeError("boom"), "hsi": []}, {}, NOW)
    assert uni.indices["sti"] == {"source": "missing", "date": None, "count": 0}
    assert uni.indices["hsi"]["source"] == "missing"
    assert set(uni.indices) == set(config.INDICES)
    assert uni.members == {}


def test_overlap_is_deduplicated_with_uk_region(monkeypatch):
    monkeypatch.setitem(config.INDICES, "ftse100", ("UK", 1, 10, "x"))
    monkeypatch.setitem(config.INDICES, "stoxx600", ("Europe", 1, 10, "x"))
    scraped = {"stoxx600": parse_stoxx600(fixture("stoxx600.html")),
               "ftse100": parse_ftse100(fixture("ftse100.html"))}
    uni = merge_universe(scraped, {}, NOW)
    nxt = uni.members["NXT.L"]
    assert nxt.region == "UK"
    assert nxt.indices == ["ftse100", "stoxx600"]
    assert nxt.wiki_sectors == ["Retailers", "Retail"]
    assert sum(1 for t in uni.members if t == "NXT.L") == 1
    assert uni.members["MC.PA"].region == "Europe"


def test_pre_exclusion(monkeypatch):
    monkeypatch.setitem(config.INDICES, "ftse100", ("UK", 1, 10, "x"))
    monkeypatch.setitem(config.INDICES, "stoxx600", ("Europe", 1, 10, "x"))
    uni = merge_universe({"stoxx600": parse_stoxx600(fixture("stoxx600.html")),
                          "ftse100": parse_ftse100(fixture("ftse100.html"))}, {}, NOW)
    assert uni.members["SIE.DE"].pre_excluded is False      # "Industrial Goods and Services"
    assert uni.members["BNP.PA"].pre_excluded is True
    assert uni.members["AV.L"].pre_excluded is True          # Life Insurance
    assert uni.members["SMT.L"].pre_excluded is True         # Closed End Investments
    assert uni.members["NXT.L"].pre_excluded is False


def test_pre_exclusion_words():
    for sector in ("Banks", "Financials", "Real Estate", "Investment Banking and Brokerage",
                   "Closed End Investments", "Asset Managers", "Private Equity", "Insurance"):
        assert is_pre_excluded([sector], "X", "US"), sector
    for sector in ("Industrial Goods and Services", "Retailers", "Technology", "Energy"):
        assert not is_pre_excluded([sector], "X", "US"), sector
    assert is_pre_excluded([], "Alpha Investment Trust", "UK")
    assert not is_pre_excluded([], "Alpha Investment Trust", "US")


def test_saved_lists_alone_and_bad_cache_entries():
    cached = cache_with("sti", sti(30))
    cached["indices"]["sti"]["members"].append({"ticker": "bad ticker", "name": "x"})
    cached["indices"]["hsi"] = "garbage"
    uni = merge_universe({}, cached, NOW)
    assert len(uni.members) == 30
    assert merge_universe({}, None, NOW).members == {}
    assert merge_universe({}, {"indices": []}, NOW).members == {}
