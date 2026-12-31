"""PURE. Merge scraped index lists, validate their size, fall back to the cache."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from . import config
from .tickers import is_valid

log = logging.getLogger(__name__)


@dataclass
class Member:
    ticker: str
    name: str
    region: str
    indices: list[str]
    wiki_sectors: list[str]
    pre_excluded: bool = False


@dataclass
class Universe:
    members: dict[str, Member] = field(default_factory=dict)
    indices: dict[str, dict] = field(default_factory=dict)   # status.json "indices"
    cache: dict = field(default_factory=dict)                # data/universe.json content
    changed: bool = False


def is_pre_excluded(wiki_sectors: list[str], name: str, region: str) -> bool:
    for sector in wiki_sectors:
        low = (sector or "").lower()
        if any(word in low for word in config.PRE_EXCLUDE_WORDS):
            return True
    return region == "UK" and "investment trust" in (name or "").lower()


def _as_dicts(items) -> list[dict]:
    out = []
    for c in items:
        if isinstance(c, dict):
            ticker, name, sector = c.get("ticker"), c.get("name"), c.get("wiki_sector")
        else:
            ticker, name, sector = c.ticker, c.name, c.wiki_sector
        if not is_valid(ticker) or not isinstance(name, str) or not name.strip():
            continue
        out.append({"ticker": ticker, "name": name.strip(),
                    "wiki_sector": sector if isinstance(sector, str) and sector else None})
    return out


def _unique(members: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for m in members:
        if m["ticker"] not in seen:
            seen.add(m["ticker"])
            out.append(m)
    return out


def merge_universe(scraped: dict, cached: dict | None, now: datetime) -> Universe:
    today = now.date().isoformat()
    old_indices = (cached or {}).get("indices") or {}
    if not isinstance(old_indices, dict):
        old_indices = {}
    uni = Universe()
    new_indices: dict[str, dict] = {}

    for index, (region, low, high, _page) in config.INDICES.items():
        result = scraped.get(index)
        old = old_indices.get(index) if isinstance(old_indices.get(index), dict) else None
        old_members = _as_dicts(old.get("members") or []) if old else []
        live = None
        if isinstance(result, BaseException):
            log.warning("%s: scrape failed: %s", index, result)
        elif result is not None:
            candidate = _unique(_as_dicts(result))
            if low <= len(candidate) <= high:
                live = candidate
            else:
                log.warning("%s: %d members is outside %d-%d", index, len(candidate), low, high)

        if live is not None:
            members = live
            uni.indices[index] = {"source": "live", "date": today, "count": len(live)}
            if old and old_members == live:
                new_indices[index] = old
            else:
                new_indices[index] = {"fetched": today, "members": live}
                uni.changed = True
        elif old_members:
            members = old_members
            new_indices[index] = old
            uni.indices[index] = {"source": "cached", "date": old.get("fetched"),
                                  "count": len(old_members)}
        else:
            members = []
            uni.indices[index] = {"source": "missing", "date": None, "count": 0}

        for m in members:
            existing = uni.members.get(m["ticker"])
            if existing is None:
                existing = Member(m["ticker"], m["name"], region, [], [])
                uni.members[m["ticker"]] = existing
            existing.indices.append(index)
            if m["wiki_sector"] and m["wiki_sector"] not in existing.wiki_sectors:
                existing.wiki_sectors.append(m["wiki_sector"])

    for member in uni.members.values():
        member.pre_excluded = is_pre_excluded(member.wiki_sectors, member.name, member.region)
    uni.cache = {"schema": 1, "indices": new_indices}
    return uni


def from_cache(cached: dict | None, now: datetime) -> Universe:
    """The universe as last saved, with no scraping (used by the portfolio job)."""
    return merge_universe({}, cached, now)
