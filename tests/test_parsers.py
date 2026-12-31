import pytest

from traderscore import parsers
from traderscore.parsers import PARSERS, find_table

from helpers import fixture


def by_ticker(items):
    return {c.ticker: c for c in items}


def test_sp500_skips_decoy_and_bad_symbol():
    rejects = []
    got = by_ticker(parsers.parse_sp500(fixture("sp500.html"), rejects))
    assert list(got) == ["MMM", "BRK-B", "GOOGL", "GOOG"]
    assert got["BRK-B"].wiki_sector == "Financials"
    assert got["MMM"].name == "3M" and got["MMM"].region == "US" and got["MMM"].index == "sp500"
    assert rejects == [("sp500", "A;ls")]


def test_ftse100_trailing_dots_and_footnotes():
    got = by_ticker(parsers.parse_ftse100(fixture("ftse100.html")))
    assert list(got) == ["AV.L", "BT-A.L", "NXT.L", "RR.L", "SMT.L"]
    assert got["RR.L"].name == "Rolls-Royce Holdings"
    assert got["AV.L"].wiki_sector == "Life Insurance"
    assert got["NXT.L"].region == "UK"


def test_ftse250_reordered_columns():
    got = by_ticker(parsers.parse_ftse250(fixture("ftse250.html")))
    assert list(got) == ["HWDN.L", "CTY.L", "GRG.L"]
    assert got["HWDN.L"].name == "Howden Joinery"
    assert got["HWDN.L"].index == "ftse250"


def test_stoxx600_uses_listing_and_country():
    rejects = []
    got = by_ticker(parsers.parse_stoxx600(fixture("stoxx600.html"), rejects))
    assert list(got) == ["NOVO-B.CO", "MC.PA", "ASML.AS", "NXT.L", "SIE.DE", "BNP.PA", "ETE.AT"]
    assert got["SIE.DE"].wiki_sector == "Industrial Goods and Services"
    assert got["MC.PA"].region == "Europe"
    assert rejects == [("stoxx600", "QQQ")]


def test_nikkei_list_items():
    got = by_ticker(parsers.parse_nikkei(fixture("nikkei225.html")))
    assert list(got) == ["2802.T", "2801.T", "8306.T", "285A.T"]
    assert got["2802.T"].name == "Ajinomoto Co., Inc."
    assert got["2801.T"].name == "Kikkoman Corp."
    assert got["285A.T"].name == "Kioxia Holdings"          # nested list, alphanumeric code
    assert got["8306.T"].wiki_sector == "Banking"
    assert got["2802.T"].wiki_sector == "Foods"


def test_hsi_zero_pads():
    got = by_ticker(parsers.parse_hsi(fixture("hsi.html")))
    assert list(got) == ["0005.HK", "9988.HK", "0700.HK"]
    assert got["0005.HK"].wiki_sector == "Finance"
    assert got["9988.HK"].region == "Asia-Pacific"


def test_sti_has_no_sector():
    got = by_ticker(parsers.parse_sti(fixture("sti.html")))
    assert list(got) == ["D05.SI", "BS6.SI", "Z74.SI"]
    assert got["D05.SI"].wiki_sector is None
    assert got["BS6.SI"].name == "Yangzijiang Shipbuilding"


def test_asx200():
    got = by_ticker(parsers.parse_asx200(fixture("asx200.html")))
    assert list(got) == ["BHP.AX", "CBA.AX", "WES.AX"]
    assert got["CBA.AX"].wiki_sector == "Financials"


@pytest.mark.parametrize("index", sorted(PARSERS))
@pytest.mark.parametrize("html", ["", "<html><body><p>Nothing here</p></body></html>",
                                  "<table><tr><th>Unrelated</th></tr><tr><td>x</td></tr></table>"])
def test_empty_page_gives_empty_list(index, html):
    assert PARSERS[index](html) == []


def test_find_table_is_not_positional():
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(fixture("ftse100.html"), "lxml")
    table, _row, columns = find_table(soup, ["company", "ticker", "ftse industry"])
    assert table.get("id") == "constituents"
    assert columns == {"company": 0, "ticker": 1, "ftse industry": 2}
    assert find_table(soup, ["company", "nonsense"]) is None
