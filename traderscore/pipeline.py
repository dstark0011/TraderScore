"""Orchestration. Network clients are injected, so everything here runs offline in tests."""
from __future__ import annotations

import logging
import re
import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import MODEL_VERSION, config, quotes, store
from .fundamentals import (age_days, auto_cap, coverage, has_data, is_yahoo_excluded,
                           normalise_info, refresh_queue, sanitise)
from .fx import Rates, build_rates
from .markets import drop_incomplete, split_unit
from .metrics import evaluate
from .net_yahoo import RateLimited, RefreshStopped
from .parsers import PARSERS
from .rolling import movement
from .scoring import DATA_ERROR, EXCLUDED_REASONS, Candidate, pre_screen, rank_all
from .universe import merge_universe

log = logging.getLogger(__name__)

_CCY_RE = re.compile(r"[A-Z]{3}")
_METRIC_KEYS = ("roe", "roa", "op_margin", "cash_conv", "fcf_yield", "earn_yield",
                "ebitda_ev", "net_debt_ebitda", "mom_12_1", "mom_6")


def _stamp(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def _dict(obj) -> dict:
    return obj if isinstance(obj, dict) else {}


def parse_max_refresh(text) -> int | None:
    """An integer from 0 to 2000, or None (automatic) for blank or anything else."""
    text = "" if text is None else str(text).strip()
    if not text:
        return None
    if not re.fullmatch(r"[0-9]{1,4}", text) or int(text) > config.MAX_REFRESH_INPUT:
        log.warning("max_refresh is not an integer from 0 to %d; using automatic",
                    config.MAX_REFRESH_INPUT)
        return None
    return int(text)


def _wanted_currencies(cache: dict) -> set[str]:
    wanted = set(config.FX_CURRENCIES)
    for rec in cache.values():
        if isinstance(rec, dict):
            for key in ("ccy", "fccy"):
                if isinstance(rec.get(key), str):
                    major = split_unit(rec[key])[0]
                    if _CCY_RE.fullmatch(major):
                        wanted.add(major)
    wanted.discard("GBP")
    return wanted


def _round(value, places=4):
    return None if value is None else round(value, places) + 0.0


def _entry(c: Candidate, move: dict) -> dict:
    rec, ev = c.rec, c.ev
    return {
        "rank": c.rank, "ticker": c.ticker, "name": c.name, "region": c.region,
        "country": rec.get("country"), "sector": rec.get("sector"),
        "industry": rec.get("industry"), "score": c.score, "pillars": c.pillars,
        "metrics": {k: _round(ev.metrics.get(k)) for k in _METRIC_KEYS},
        "peer_group": c.peer_group, "mcap_gbp": int(round(ev.mcap_gbp)),
        "price": ev.price, "currency": rec.get("ccy"), "price_date": ev.price_date,
        "fundamentals_date": rec.get("at"), "flags": list(c.flags), "move": move,
    }


def _quote_currency(rec) -> str | None:
    """The currency Yahoo quotes the shares in (`GBp` is pence), if the cache holds one."""
    ccy = rec.get("ccy") if has_data(rec) else None
    return ccy if isinstance(ccy, str) and ccy else None


def _name(rec, fallback: str) -> str:
    name = rec.get("name") if has_data(rec) else None
    return name if isinstance(name, str) and name else fallback


def _clean_cache(raw) -> dict:
    """The fundamentals cache with every record type-checked (see fundamentals.sanitise)."""
    out = {}
    for ticker, rec in _dict(raw).items():
        rec = sanitise(rec)
        if isinstance(ticker, str) and rec is not None:
            out[ticker] = rec
    return out


def fx_gaps(uni, cache: dict, rates: Rates) -> dict[str, int]:
    """{currency with no rate: number of companies that need it}, large gaps only.

    A company needs its quote currency and its financial-statement currency. Companies that
    are never scored (financials, non-equities) do not count. A gap is large when it covers
    at least FX_GAP_MIN_COMPANIES companies or FX_GAP_MIN_SHARE of the universe.
    """
    needed: dict[str, int] = {}
    for ticker, member in uni.members.items():
        rec = cache.get(ticker)
        if member.pre_excluded or not has_data(rec) or is_yahoo_excluded(rec):
            continue
        majors = {split_unit(rec[k])[0] for k in ("ccy", "fccy") if isinstance(rec.get(k), str)}
        for major in majors:
            if rates.get(major) is None:
                needed[major] = needed.get(major, 0) + 1
    share = config.FX_GAP_MIN_SHARE * len(uni.members)
    return {c: n for c, n in sorted(needed.items())
            if n >= config.FX_GAP_MIN_COMPANIES or n >= share}


def _provisional_reasons(uni, gaps: dict[str, int]) -> list[str]:
    """Plain sentences for a run that is incomplete for a reason other than low coverage."""
    out = []
    missing = [config.INDEX_NAMES.get(i, i) for i, item in uni.indices.items()
               if item.get("source") == "missing"]
    if missing:
        out.append(("The company list for " + ", ".join(missing) + " could not be fetched and "
                    "no saved copy exists, so those companies are missing."))
    for ccy, count in gaps.items():
        out.append(f"No exchange rate for {ccy} was available, so {count} "
                   f"{'company that needs' if count == 1 else 'companies that need'} it "
                   "could not be scored.")
    return out


def _load_history(folder: Path, run_date: str) -> list[dict]:
    if not folder.is_dir():
        return []
    names = sorted(p for p in folder.glob("*.json") if p.stem < run_date)
    return [_dict(store.load(p, {})) for p in names[-config.HISTORY_SNAPSHOTS:]]


def run_score(root, fetch_page, yahoo, now: datetime, max_refresh: int | None = None,
              monotonic=time.monotonic) -> dict:
    """Scrape, fetch, score and publish. Returns the status that was written."""
    root = Path(root)
    data, out = root / "data", root / "docs" / "data"
    run_date = now.date().isoformat()
    cache = _clean_cache(store.load(data / "fundamentals.json", {}))
    cached_fx = Rates.from_json(store.load(data / "fx.json", {}))
    previous_status = _dict(store.load(out / "status.json", {}))

    status = {"schema": 1, "attempted_at": _stamp(now), "ok": False, "message": None,
              "last_published": previous_status.get("last_published"),
              "universe": {"total": 0, "excluded": 0, "with_fundamentals": 0, "with_prices": 0,
                           "scored": 0, "coverage": 0.0},
              "fundamentals": {"refreshed": 0, "failed": 0, "oldest_used": None,
                               "median_age_days": None, "rate_limited": False},
              "indices": {}, "unscored": {}, "fx_date": None}

    def finish(message: str | None) -> dict:
        status["message"] = message
        store.save(out / "status.json", status, indent=1)
        log.info("status: ok=%s %s", status["ok"], message or "")
        return status

    # 1. Universe.
    scraped: dict = {}
    rejects: list = []
    for index in config.INDICES:
        try:
            scraped[index] = PARSERS[index](fetch_page(index), rejects)
        except Exception as exc:                           # noqa: BLE001 - falls back to cache
            scraped[index] = exc
    if rejects:
        log.warning("%d symbols could not be converted", len(rejects))
    uni = merge_universe(scraped, store.load(data / "universe.json", {}), now)
    if uni.changed:
        store.save(data / "universe.json", uni.cache, indent=1)
    status["indices"] = uni.indices
    status["universe"].update(coverage(uni, cache, now))
    if not uni.members:
        return finish("The company lists could not be fetched, so nothing was scored.")

    # 2. FX.
    try:
        fx_quotes = yahoo.fetch_fx(_wanted_currencies(cache))
    except Exception as exc:                               # noqa: BLE001 - use cached rates
        log.warning("FX fetch failed: %s", exc)
        fx_quotes = {}
    rates = build_rates(fx_quotes, cached_fx, now)
    status["fx_date"] = rates.date
    if not rates.usable():
        return finish("Exchange rates could not be fetched, so nothing was scored.")
    store.save(data / "fx.json", rates.to_json(), indent=1)

    # 3. Prices first, so a ranking can still be published from cached fundamentals.
    price_tickers = [t for t, m in uni.members.items()
                     if not m.pre_excluded and not is_yahoo_excluded(cache.get(t))]
    # Companies that are never scored but whose quote currency is known are priced as well,
    # for the prices file only: a simulated position in a company that Yahoo later files
    # under financials can still be valued. They play no part in scoring or coverage.
    scoreable = set(price_tickers)
    quote_only = [t for t in uni.members
                  if t not in scoreable and _quote_currency(cache.get(t))]
    price_start = now.date() - timedelta(days=config.PRICE_LOOKBACK_DAYS)
    try:
        frames = yahoo.fetch_prices(price_tickers + quote_only, price_start)
    except Exception as exc:                               # noqa: BLE001 - guard handles it
        log.warning("price fetch failed: %s", exc)
        frames = {}

    # 4. Fundamentals.
    cap = max_refresh if max_refresh is not None else auto_cap(status["universe"]["coverage"])
    queue = refresh_queue(uni, cache, now, cap)
    refreshed = failed = 0
    refresh_started = monotonic()
    for done, ticker in enumerate(queue, start=1):
        if monotonic() - refresh_started > config.REFRESH_TIME_BUDGET_S:
            log.warning("refresh stopped by the time budget after %d", done - 1)
            break
        try:
            info = yahoo.fetch_info(ticker)
        except RateLimited:
            status["fundamentals"]["rate_limited"] = True
            log.warning("refresh stopped by a rate limit after %d", done - 1)
            break
        except RefreshStopped as exc:
            log.warning("refresh stopped: %s", exc)
            break
        record = normalise_info(ticker, info, now, old=cache.get(ticker),
                                wiki_name=uni.members[ticker].name)
        cache[ticker] = record
        if record.get("fail"):
            failed += 1
        else:
            refreshed += 1
        if done % config.SAVE_EVERY == 0:
            store.save_lines(data / "fundamentals.json", cache)
    store.save_lines(data / "fundamentals.json", cache)
    status["fundamentals"].update(refreshed=refreshed, failed=failed)

    # 5. Metrics, screen, score. One company's data must never be able to stop the run.
    candidates = []
    errors = 0
    for ticker, member in uni.members.items():
        rec = cache.get(ticker)
        rec = rec if has_data(rec) else None
        c = Candidate(ticker, _name(rec, member.name), member.region, member.pre_excluded, rec)
        try:
            if pre_screen(c, now) is None:
                c.ev = evaluate(rec, frames.get(ticker), rates, ticker, now)
        except Exception as exc:                           # noqa: BLE001 - counted, not fatal
            log.warning("%s: left unscored after an unexpected error: %r", ticker, exc)
            c.ev, c.error = None, DATA_ERROR
            errors += 1
        candidates.append(c)
    if errors:
        log.warning("%d companies were left unscored after unexpected errors", errors)
    ranked, unscored = rank_all(candidates, now)

    priced = [t for t in price_tickers
              if t in frames and drop_incomplete(frames[t].close, t, now)]
    price_coverage = len(priced) / len(price_tickers) if price_tickers else 0.0
    with_prices = sum(1 for t in priced if not is_yahoo_excluded(cache.get(t)))
    cov = coverage(uni, cache, now)
    # Provisional: low coverage, a whole index missing, or a currency many companies need.
    # A provisional run is published but never used for movement (rolling.py).
    reasons = _provisional_reasons(uni, fx_gaps(uni, cache, rates))
    provisional = cov["coverage"] < config.PROVISIONAL_BELOW or bool(reasons)
    status["universe"] = {**cov, "coverage": round(cov["coverage"], 3),
                          "with_prices": with_prices, "scored": len(ranked)}
    counts: dict[str, int] = {}
    for reason in unscored.values():
        if reason not in EXCLUDED_REASONS:
            counts[reason] = counts.get(reason, 0) + 1
    status["unscored"] = dict(sorted(counts.items()))
    ages = [age_days(c.rec, now) for c in ranked]
    if ages:
        status["fundamentals"]["oldest_used"] = min(c.rec["at"] for c in ranked)
        status["fundamentals"]["median_age_days"] = int(statistics.median(ages))

    # 6. Publish guard. The prices file depends on prices alone, so it is written whenever
    # price coverage is good enough, even if too few companies could be scored.
    if price_coverage >= config.MIN_PRICE_COVERAGE:
        store.save(out / "quotes.json", quotes.build(
            {t: _name(cache.get(t), m.name) for t, m in uni.members.items()},
            {t: _quote_currency(cache.get(t)) for t in uni.members},
            frames, rates, now, price_start))
    if price_coverage < config.MIN_PRICE_COVERAGE:
        return finish(" ".join([f"Prices were found for only {price_coverage:.0%} of companies, "
                                "so the previous results were kept."] + reasons))
    if len(ranked) < config.MIN_SCORED_TO_PUBLISH:
        return finish(" ".join([f"Only {len(ranked)} companies could be scored, "
                                "so the previous results were kept."] + reasons))

    names = {c.ticker: c.name for c in candidates}
    moved = movement([c.ticker for c in ranked], _load_history(out / "history", run_date),
                     run_date, provisional=provisional, names=names)
    latest = {"schema": 1, "model_version": MODEL_VERSION, "run_date": run_date,
              "generated_at": _stamp(now), "provisional": provisional, "scored": len(ranked),
              "previous_run": moved["previous_run"],
              "top": [_entry(c, moved["moves"][c.ticker]) for c in ranked[:config.TOP_N]],
              "left": moved["left"]}
    scores = {"schema": 1, "run_date": run_date,
              "columns": ["rank", "ticker", "name", "region", "sector", "score", "quality",
                          "value", "momentum"],
              "rows": [[c.rank, c.ticker, c.name, c.region, c.rec.get("sector"), c.score,
                        c.pillars["quality"], c.pillars["value"], c.pillars["momentum"]]
                       for c in ranked]}
    snapshot = {"schema": 1, "date": run_date, "model_version": MODEL_VERSION,
                "provisional": provisional, "scored": len(ranked),
                "top": [[c.ticker, c.score] for c in ranked[:config.HISTORY_TOP_N]]}
    store.save(out / "latest.json", latest, indent=1)
    store.save(out / "scores.json", scores)
    store.save(out / "history" / f"{run_date}.json", snapshot)
    status["ok"] = True
    status["last_published"] = run_date
    return finish(" ".join(reasons + ["These results are provisional."]) if reasons else None)
