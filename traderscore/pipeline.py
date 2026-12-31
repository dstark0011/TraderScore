"""Orchestration. Network clients are injected, so everything here runs offline in tests."""
from __future__ import annotations

import logging
import re
import statistics
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import MODEL_VERSION, commands, config, portfolio, store
from .fundamentals import (age_days, auto_cap, coverage, has_data, is_yahoo_excluded,
                           normalise_info, refresh_queue, sanitise)
from .fx import Rates, build_rates
from .markets import drop_incomplete, split_unit
from .metrics import evaluate
from .net_yahoo import RateLimited, RefreshStopped
from .parsers import PARSERS
from .rolling import movement
from .scoring import DATA_ERROR, EXCLUDED_REASONS, Candidate, pre_screen, rank_all
from .universe import from_cache, merge_universe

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


# ------------------------------------------------------------------------------------ score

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
        quotes = yahoo.fetch_fx(_wanted_currencies(cache))
    except Exception as exc:                               # noqa: BLE001 - use cached rates
        log.warning("FX fetch failed: %s", exc)
        quotes = {}
    rates = build_rates(quotes, cached_fx, now)
    status["fx_date"] = rates.date
    if not rates.usable():
        return finish("Exchange rates could not be fetched, so nothing was scored.")
    store.save(data / "fx.json", rates.to_json(), indent=1)

    # 3. Prices first, so a ranking can still be published from cached fundamentals.
    price_tickers = [t for t, m in uni.members.items()
                     if not m.pre_excluded and not is_yahoo_excluded(cache.get(t))]
    try:
        frames = yahoo.fetch_prices(price_tickers,
                                    now.date() - timedelta(days=config.PRICE_LOOKBACK_DAYS))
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
        name = (rec or {}).get("name")
        c = Candidate(ticker, name if isinstance(name, str) and name else member.name,
                      member.region, member.pre_excluded, rec)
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

    # 6. Publish guard.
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


# -------------------------------------------------------------------------------- portfolio

def quote_start(pos: dict | None, now: datetime) -> date:
    """First day of the price window needed for a position (or for a new one when None).

    It reaches back to the day the position's splits were last applied (`splits_through`, or
    the entry date), however long ago, so a split during a long gap in valuation is seen.
    """
    start = now.date() - timedelta(days=config.QUOTE_LOOKBACK_DAYS)
    for key in ("splits_through", "entry_price_date"):
        try:
            start = min(start, date.fromisoformat((pos or {}).get(key)))
            break
        except (TypeError, ValueError):
            continue
    return start - timedelta(days=config.QUOTE_MARGIN_DAYS)


class _Market:
    """Memoised quotes and FX for one portfolio run."""

    def __init__(self, yahoo, cached_fx: Rates, now: datetime):
        self.yahoo, self.cached, self.now = yahoo, cached_fx, now
        self.quotes: dict = {}                 # ticker -> (window start, quote or None)
        self.rates = Rates()
        self.asked: set[str] = set()

    def quote(self, ticker: str, start: date | None = None):
        """A quote whose window begins on or before `start`.

        A held result is reused only if its window is at least as long; a shorter one is
        fetched again, so a short window can never stand in for a long one.
        """
        start = start or quote_start(None, self.now)
        held = self.quotes.get(ticker)
        if held is None or start < held[0]:
            try:
                quote = self.yahoo.fetch_quote(ticker, start)
            except Exception as exc:                       # noqa: BLE001 - "unavailable"
                log.warning("%s: quote failed: %s", ticker, exc)
                quote = None
            self.quotes[ticker] = (start, quote)
        return self.quotes[ticker][1]

    def need(self, currencies) -> Rates:
        majors = {split_unit(c)[0] for c in currencies if isinstance(c, str)}
        new = {m for m in majors if m != "GBP" and m not in self.asked and _CCY_RE.fullmatch(m)}
        if new:
            self.asked |= new
            try:
                quotes = self.yahoo.fetch_fx(new)
            except Exception as exc:                       # noqa: BLE001 - cached or absent
                log.warning("FX fetch failed: %s", exc)
                quotes = {}
            only = Rates({c: r for c, r in self.cached.rates.items() if c in new},
                         {c: d for c, d in self.cached.dates.items() if c in new})
            built = build_rates(quotes, only, self.now)
            self.rates.rates.update(built.rates)
            self.rates.dates.update(built.dates)
        return self.rates


def _opened_result(pos: dict) -> dict:
    return {"outcome": "opened", "ticker": pos["ticker"], "name": pos["name"],
            "cost_gbp": pos["cost_gbp"], "price": pos["entry_price"],
            "currency": pos["currency"], "price_date": pos["entry_price_date"],
            "units": pos["units"]}


def _closed_result(closed: dict, used_mark: bool) -> dict:
    return {"outcome": "closed", "ticker": closed["ticker"], "name": closed["name"],
            "cost_gbp": closed["cost_gbp"], "price": closed["exit_price"],
            "currency": closed["currency"], "price_date": closed["exit_price_date"],
            "proceeds_gbp": closed["proceeds_gbp"], "pnl_gbp": closed["pnl_gbp"],
            "pnl_pct": closed["pnl_pct"], "used_mark": used_mark}


_REJECTED = ("duplicate", "unknown_ticker", "not_open", "price_suspect")


def _earlier_result(pf: dict, number: int) -> tuple[dict, str]:
    """(result, close reason) of an issue that was decided earlier but is still open."""
    for pos in pf["closed"]:
        if pos.get("close_issue") == number:
            return _closed_result(pos, False), "completed"
    for pos in pf["open"] + pf["closed"]:
        if pos.get("open_issue") == number:
            return _opened_result(pos), "completed"
    stored = _dict(pf.get("rejected_issues")).get(str(number))
    if isinstance(stored, dict) and stored.get("outcome") in _REJECTED:
        return {"outcome": stored["outcome"], "ticker": stored.get("ticker")}, "not_planned"
    return {"outcome": "handled"}, "not_planned"


def run_portfolio(root, yahoo, github, now: datetime, owner: str,
                  only_sweep: bool = False) -> list[dict]:
    """Sweep tracking issues, value positions, save. Returns the replies still to be sent."""
    root = Path(root)
    data, out = root / "data", root / "docs" / "data"
    pf = store.load(out / "portfolio.json", None)
    hist = store.load(out / "portfolio_history.json", None)
    pf = portfolio.empty() if pf is None else pf
    hist = portfolio.empty_history() if hist is None else hist
    portfolio.validate(pf, hist)

    uni = from_cache(store.load(data / "universe.json", {}), now)
    fundamentals = _dict(store.load(data / "fundamentals.json", {}))
    scores = _dict(store.load(out / "scores.json", {}))
    standing = {}
    for row in scores.get("rows") or []:
        if isinstance(row, list) and len(row) >= 6:
            standing[row[1]] = (row[0], row[5])
    market = _Market(yahoo, Rates.from_json(store.load(data / "fx.json", {})), now)

    def name_of(ticker: str) -> str:
        rec = fundamentals.get(ticker)
        if has_data(rec) and isinstance(rec.get("name"), str) and rec["name"]:
            return rec["name"]
        return uni.members[ticker].name if ticker in uni.members else ticker

    results: list[dict] = []
    changed = False

    def answer(number: int, result: dict, close: str | None, comment: bool = True):
        results.append({"number": number, "close": close, "outcome": result["outcome"],
                        "comment": commands.reply_text(result) if comment else None})

    def decide(number: int, result: dict, close: str):
        """Record the decision first, whatever it is; the reply can be retried, the action not."""
        nonlocal changed
        rejected = result["outcome"] in _REJECTED
        portfolio.mark_handled(pf, number, {"outcome": result["outcome"],
                                            "ticker": result.get("ticker")} if rejected else None)
        changed = True
        answer(number, result, close)

    # A failure to read the issues is reported, and must not stop the valuation below.
    issues: list = []
    listed = False
    sweep_message = None
    if github is not None and owner:
        try:
            issues = github.list_open_issues(owner)
            listed = isinstance(issues, list)
        except Exception as exc:                           # noqa: BLE001 - reported in status
            log.warning("tracking issues could not be read: %r", exc)
        if not listed:
            issues = []
            sweep_message = ("Track and Stop tracking requests could not be read from GitHub at "
                             "the last run. They stay open there and will be tried again.")
    issues = [i for i in issues if isinstance(i, dict) and isinstance(i.get("number"), int)]
    unanswered: list[int] = []
    for issue in sorted(issues, key=lambda i: i["number"]):
        if issue.get("pull_request") is not None:
            continue
        login = str(_dict(issue.get("user")).get("login") or "")
        if login.lower() != owner.lower():
            continue                                   # strangers get no reply at all
        number = issue["number"]
        if number in pf["handled_issues"]:
            # Decided at an earlier run, but the reply or the close never arrived. Only the
            # reply is repeated, whatever the title says now: an issue never acts twice.
            earlier, close = _earlier_result(pf, number)
            answer(number, earlier, close)
            unanswered.append(number)
            continue
        command = commands.parse_title(issue.get("title"))
        if command is None:
            continue              # not exactly "track X" / "untrack X": left completely alone
        ticker = command.ticker
        if command.action == "track":
            if portfolio.find_open(pf, ticker):
                decide(number, {"outcome": "duplicate", "ticker": ticker}, "not_planned")
            elif ticker not in uni.members:
                decide(number, {"outcome": "unknown_ticker", "ticker": ticker}, "not_planned")
            else:
                quote = market.quote(ticker)
                if portfolio.entry_price_suspect(quote, ticker, now):
                    decide(number, {"outcome": "price_suspect", "ticker": ticker}, "not_planned")
                    continue
                rates = market.need([quote.currency]) if quote else market.rates
                pos = portfolio.open_position(pf, ticker, name_of(ticker), quote, rates, now,
                                              number)
                if pos is None:                        # no decision yet: tried again next run
                    answer(number, {"outcome": "unavailable", "ticker": ticker}, None,
                           comment=not issue.get("comments"))
                else:
                    portfolio.set_standing(pos, True, standing.get(ticker))
                    decide(number, _opened_result(pos), "completed")
        else:
            pos = portfolio.find_open(pf, ticker)
            if pos is None:
                decide(number, {"outcome": "not_open", "ticker": ticker}, "not_planned")
            else:
                quote = market.quote(ticker, quote_start(pos, now))
                rates = market.need([pos["currency"]])
                closed, used_mark = portfolio.close_position(pf, ticker, quote, rates, now,
                                                             number)
                decide(number, _closed_result(closed, used_mark), "completed")

    if github is not None and owner:
        if listed and unanswered:
            sweep_message = (f"Replies to {len(unanswered)} earlier "
                             f"{'request' if len(unanswered) == 1 else 'requests'} had not "
                             "arrived on GitHub and were sent again.")
        new_status = portfolio.issues_status(listed, sweep_message, unanswered)
        if pf.get("issues_status") != new_status:
            pf["issues_status"] = new_status
            changed = True

    if not only_sweep and (pf["open"] or pf["closed"]):
        rates = market.need([p["currency"] for p in pf["open"]])
        for pos in pf["open"]:
            portfolio.revalue(pos, market.quote(pos["ticker"], quote_start(pos, now)), rates, now)
            if uni.members:
                portfolio.set_standing(pos, pos["ticker"] in uni.members,
                                       standing.get(pos["ticker"]))
        changed = True

    if changed:
        portfolio.finish(pf, now)
        portfolio.upsert_history(hist, pf, now)
        store.save(out / "portfolio.json", pf, indent=1)
        if hist["rows"]:
            store.save(out / "portfolio_history.json", hist)
    return results


def run_reply(github, results: list) -> int:
    """Comment and close. A failed reply is logged; the next sweep sends it again."""
    failures = 0
    for item in results if isinstance(results, list) else []:
        try:
            number = int(item["number"])
            if item.get("comment"):
                github.comment(number, str(item["comment"]))
            if item.get("close"):
                github.close(number, item["close"])
        except Exception as exc:                           # noqa: BLE001 - keep replying
            failures += 1
            log.warning("reply to an issue failed: %s", exc)
    return failures
