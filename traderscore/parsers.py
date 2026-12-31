"""PURE. HTML text -> constituent lists. Parsers only parse; counts are checked in universe.py."""
from __future__ import annotations

import copy
import logging
import re
import unicodedata
from dataclasses import dataclass

from bs4 import BeautifulSoup

from . import config
from .tickers import stoxx_suffix, to_yahoo

log = logging.getLogger(__name__)

_FOOTNOTE_RE = re.compile(r"\[[^\]]*\]")
_SPACE_RE = re.compile(r"\s+")
_TYO_RE = re.compile(r"TYO:\s*([0-9][0-9A-Z]{3})\b")


@dataclass(frozen=True)
class Constituent:
    ticker: str
    name: str
    region: str
    index: str
    wiki_sector: str | None


def _text(node, separator: str = " ") -> str:
    raw = node.get_text(separator, strip=True) if separator else node.get_text()
    text = unicodedata.normalize("NFKC", raw)
    text = _FOOTNOTE_RE.sub("", text)
    return _SPACE_RE.sub(" ", text).strip()


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "lxml")


def _header_cells(table):
    for row in table.find_all("tr"):
        cells = row.find_all("th", recursive=False)
        if cells:
            return row, cells
    return None, []


def find_table(soup, required_headers):
    """First table whose headers include, by prefix match, every required header.

    Returns (table, header_row, {required: column index}) or None. Never positional.
    """
    wanted = [h.lower() for h in required_headers]
    for table in soup.find_all("table"):
        header_row, cells = _header_cells(table)
        if not cells:
            continue
        headers = [_text(c).lower() for c in cells]
        columns: dict[str, int] = {}
        for want in wanted:
            # Prefix match first; "ICB Supersector" style headers match by containment.
            hit = next((i for i, h in enumerate(headers) if h.startswith(want)), None)
            if hit is None:
                hit = next((i for i, h in enumerate(headers) if want in h), None)
            if hit is not None:
                columns[want] = hit
        if len(columns) == len(wanted):
            return table, header_row, columns
    return None


def _rows(html: str, required: list[str]):
    found = find_table(_soup(html), required)
    if not found:
        return
    table, header_row, columns = found
    width = max(columns.values()) + 1
    for row in table.find_all("tr"):
        if row is header_row or row.find_parent("table") is not table:
            continue
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) < width or not row.find("td", recursive=False):
            continue
        yield {name: _text(cells[i]) for name, i in columns.items()}


def _simple(html, index, suffix, sym_h, name_h, sector_h, rejects):
    region = config.INDICES[index][0]
    required = [sym_h, name_h] + ([sector_h] if sector_h else [])
    out: list[Constituent] = []
    for row in _rows(html, required):
        ticker = to_yahoo(row[sym_h], suffix)
        name = row[name_h]
        if not ticker or not name:
            _reject(index, row[sym_h], rejects)
            continue
        sector = row[sector_h] if sector_h else None
        out.append(Constituent(ticker, name, region, index, sector or None))
    return out


def _reject(index, raw, rejects):
    log.warning("%s: symbol %r could not be converted", index, raw)
    if rejects is not None:
        rejects.append((index, raw))


def parse_sp500(html: str, rejects: list | None = None) -> list[Constituent]:
    return _simple(html, "sp500", "", "symbol", "security", "gics sector", rejects)


def parse_ftse100(html: str, rejects: list | None = None) -> list[Constituent]:
    return _simple(html, "ftse100", ".L", "ticker", "company", "ftse industry", rejects)


def parse_ftse250(html: str, rejects: list | None = None) -> list[Constituent]:
    return _simple(html, "ftse250", ".L", "ticker", "company", "ftse industry", rejects)


def parse_hsi(html: str, rejects: list | None = None) -> list[Constituent]:
    return _simple(html, "hsi", ".HK", "ticker", "name", "sub-index", rejects)


def parse_sti(html: str, rejects: list | None = None) -> list[Constituent]:
    return _simple(html, "sti", ".SI", "stock symbol", "company", None, rejects)


def parse_asx200(html: str, rejects: list | None = None) -> list[Constituent]:
    return _simple(html, "asx200", ".AX", "code", "company", "sector", rejects)


def parse_stoxx600(html: str, rejects: list | None = None) -> list[Constituent]:
    out: list[Constituent] = []
    required = ["company", "ticker", "main listing", "country", "supersector"]
    for row in _rows(html, required):
        suffix = stoxx_suffix(row["main listing"], row["country"])
        ticker = to_yahoo(row["ticker"], suffix) if suffix is not None else None
        if not ticker or not row["company"]:
            _reject("stoxx600", row["ticker"], rejects)
            continue
        out.append(Constituent(ticker, row["company"], "Europe", "stoxx600",
                               row["supersector"] or None))
    return out


def parse_nikkei(html: str, rejects: list | None = None) -> list[Constituent]:
    soup = _soup(html)
    out: list[Constituent] = []
    seen: set[str] = set()
    for li in soup.find_all("li"):
        own = copy.copy(li)
        for nested in own.find_all(["ul", "ol"]):
            nested.decompose()
        text = _text(own, "")          # no separator: "(TYO: 2802)" is split across links
        codes = _TYO_RE.findall(text)
        if len(codes) != 1:
            continue
        name = text.split("(", 1)[0].strip(" ,;:-")
        ticker = to_yahoo(codes[0], ".T")
        if not ticker or not name:
            _reject("nikkei225", codes[0], rejects)
            continue
        if ticker in seen:
            continue
        seen.add(ticker)
        heading = li.find_previous(["h2", "h3", "h4"])
        sector = _text(heading) if heading is not None else None
        out.append(Constituent(ticker, name, "Asia-Pacific", "nikkei225", sector or None))
    return out


PARSERS = {
    "sp500": parse_sp500,
    "ftse100": parse_ftse100,
    "ftse250": parse_ftse250,
    "stoxx600": parse_stoxx600,
    "nikkei225": parse_nikkei,
    "hsi": parse_hsi,
    "sti": parse_sti,
    "asx200": parse_asx200,
}
