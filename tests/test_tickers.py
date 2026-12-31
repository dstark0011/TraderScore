import pytest

from traderscore import tickers
from traderscore.tickers import TICKER_RE, clean_symbol, stoxx_suffix, to_yahoo


@pytest.mark.parametrize("raw, exchange, expected", [
    ("BRK.B", "", "BRK-B"),
    ("BT.A", ".L", "BT-A.L"),
    ("AV.", ".L", "AV.L"),
    ("RR.", ".L", "RR.L"),
    ("NOVO B", ".CO", "NOVO-B.CO"),
    ("SEHK: 5", ".HK", "0005.HK"),
    ("SEHK: 9988", ".HK", "9988.HK"),
    ("SEHK:\u00a0700", ".HK", "0700.HK"),
    ("0005", ".HK", "0005.HK"),
    ("SGX: D05", ".SI", "D05.SI"),
    ("543A", ".T", "543A.T"),
    ("nxt[a]", ".L", "NXT.L"),
    ("NOVO\u00a0B [note 1]", ".CO", "NOVO-B.CO"),
    ("  mmm  ", "", "MMM"),
    ("ABBN.SW", ".SW", "ABBN.SW"),
])
def test_to_yahoo(raw, exchange, expected):
    assert to_yahoo(raw, exchange) == expected


@pytest.mark.parametrize("raw, exchange", [
    ("A;ls", ""), ("$(x)", ""), ("AB\nCD;", ""), ("A" * 30, ""), ("", ""), ("SEHK: ABC", ".HK"),
    ("X", ".ZZ"), (None, ""),
])
def test_to_yahoo_rejects(raw, exchange):
    assert to_yahoo(raw, exchange) is None


@pytest.mark.parametrize("text", ["A;ls", "$(x)", "AAPL\n", "AAPL\nrm", "A" * 30, "aapl", "",
                                  "AAPL.XX", "-AAPL", "A B"])
def test_regex_rejects(text):
    assert TICKER_RE.fullmatch(text) is None
    assert not tickers.is_valid(text)


@pytest.mark.parametrize("text", ["AAPL", "BRK-B", "NXT.L", "0005.HK", "543A.T", "NOVO-B.CO"])
def test_regex_accepts(text):
    assert tickers.is_valid(text)


def test_clean_symbol():
    assert clean_symbol("bt.a") == "BT-A"
    assert clean_symbol("AV.") == "AV"
    assert clean_symbol("novo  b") == "NOVO-B"
    assert clean_symbol("A/B") == "A-B"


@pytest.mark.parametrize("country, suffix", [
    ("France", ".PA"), ("Netherlands", ".AS"), ("Belgium", ".BR"),
    ("Portugal", ".LS"), ("Ireland", ".IR"), ("Norway", ".OL"),
])
def test_euronext_needs_country(country, suffix):
    assert stoxx_suffix("Euronext", country) == suffix
    assert stoxx_suffix("EURONEXT", country.upper()) == suffix


@pytest.mark.parametrize("listing, country, suffix", [
    ("Euronext Athens", "Greece", ".AT"),
    ("Athens Stock Exchange", "Greece", ".AT"),
    ("London Stock Exchange", "United Kingdom", ".L"),
    ("Borsa Italiana", "Italy", ".MI"),
    ("Nasdaq Stockholm", "Sweden", ".ST"),
    ("Nasdaq Copenhagen", "Denmark", ".CO"),
    ("Nasdaq Helsinki", "Finland", ".HE"),
    ("SIX Swiss Exchange", "Switzerland", ".SW"),
    ("Bolsa de Madrid", "Spain", ".MC"),
    ("Frankfurt Stock Exchange", "Germany", ".DE"),
    ("Xetra", "Germany", ".DE"),
    ("Wiener B\u00f6rse", "Austria", ".VI"),
    ("Warsaw Stock Exchange", "Poland", ".WA"),
    ("Euronext Paris", "France", ".PA"),
    ("Euronext Dublin", "Ireland", ".IR"),
    ("Oslo B\u00f8rs", "Norway", ".OL"),
    ("Euronext\u00a0[b]", "France", ".PA"),
])
def test_stoxx_suffix(listing, country, suffix):
    assert stoxx_suffix(listing, country) == suffix


def test_stoxx_unknown():
    assert stoxx_suffix("Atlantis Exchange", "Atlantis") is None
    assert stoxx_suffix("Euronext", "Greece") is None
    assert stoxx_suffix("", "") is None


def test_overrides_applied_last(monkeypatch):
    monkeypatch.setitem(tickers.OVERRIDES, "ABC.L", "XYZ.L")
    assert to_yahoo("ABC", ".L") == "XYZ.L"
