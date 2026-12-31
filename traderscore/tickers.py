"""PURE. Exchange symbol -> Yahoo symbol."""
from __future__ import annotations

import logging
import re
import unicodedata

log = logging.getLogger(__name__)

_SUFFIXES = "L|IR|PA|AS|BR|LS|MI|MC|DE|SW|ST|CO|HE|OL|WA|VI|AT|T|HK|SI|AX"
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,11}(\.(" + _SUFFIXES + r"))?$")

_FOOTNOTE_RE = re.compile(r"\[[^\]]*\]")
_SPACE_RE = re.compile(r"\s+")

# Individual symbols that Yahoo names differently. Applied last. Starts empty.
OVERRIDES: dict[str, str] = {}


def is_valid(ticker: object) -> bool:
    return isinstance(ticker, str) and TICKER_RE.fullmatch(ticker) is not None


def _base(raw: str) -> str:
    text = unicodedata.normalize("NFKC", str(raw))
    text = _FOOTNOTE_RE.sub("", text)
    return _SPACE_RE.sub(" ", text).strip().upper()


def clean_symbol(raw: str) -> str:
    text = _base(raw)
    text = text.rstrip(". ")
    text = _SPACE_RE.sub(" ", text).strip()
    return re.sub(r"[ ./]", "-", text)


def to_yahoo(raw: str, exchange: str) -> str | None:
    """`exchange` is the Yahoo suffix: "" for the United States, ".L" for London..."""
    if raw is None:
        return None
    # Drop a leading exchange label such as "SEHK:", "SGX:" or "LSE:".
    text = re.sub(r"^[A-Z]{2,8}\s*:\s*", "", _base(raw))
    if exchange == ".HK":
        if not text.isascii() or not text.isdigit():
            return None
        symbol = text.lstrip("0").rjust(4, "0")
    else:
        # A symbol that already carries this exchange's suffix is not given it twice.
        if exchange and text.endswith(exchange) and len(text) > len(exchange):
            text = text[: -len(exchange)]
        symbol = clean_symbol(text)
    ticker = symbol + exchange
    ticker = OVERRIDES.get(ticker, ticker)
    if not is_valid(ticker):
        return None
    return ticker


_LISTING_SUFFIX = {
    "london stock exchange": ".L",
    "borsa italiana": ".MI",
    "nasdaq stockholm": ".ST",
    "nasdaq copenhagen": ".CO",
    "nasdaq helsinki": ".HE",
    "six swiss exchange": ".SW",
    "bolsa de madrid": ".MC",
    "frankfurt stock exchange": ".DE",
    "xetra": ".DE",
    "wiener börse": ".VI",
    "warsaw stock exchange": ".WA",
    "euronext athens": ".AT",
    "athens stock exchange": ".AT",
    "euronext paris": ".PA",
    "euronext amsterdam": ".AS",
    "euronext brussels": ".BR",
    "euronext lisbon": ".LS",
    "euronext dublin": ".IR",
    "oslo børs": ".OL",
}
_EURONEXT_COUNTRY = {
    "france": ".PA",
    "netherlands": ".AS",
    "belgium": ".BR",
    "portugal": ".LS",
    "ireland": ".IR",
    "norway": ".OL",
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = _FOOTNOTE_RE.sub("", text)
    return _SPACE_RE.sub(" ", text).strip().casefold()


def stoxx_suffix(main_listing: str, country: str) -> str | None:
    listing = _norm(main_listing)
    # Specific names first, so "Euronext Athens" is never read as plain "Euronext".
    if listing in _LISTING_SUFFIX:
        return _LISTING_SUFFIX[listing]
    if listing == "euronext":
        suffix = _EURONEXT_COUNTRY.get(_norm(country))
        if suffix:
            return suffix
    log.warning("unknown listing %r / country %r", main_listing, country)
    return None
