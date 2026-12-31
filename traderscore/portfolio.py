"""PURE. Paper-portfolio accounting. Simulated money only.

p  = price / unit divisor (pounds, not pence)
fx = pounds per one major unit of the trading currency
"""
from __future__ import annotations

from datetime import date, datetime

from . import config
from .fx import Rates
from .markets import Quote, drop_incomplete, split_unit


class CorruptPortfolio(ValueError):
    pass


def money(x: float) -> float:
    return round(x, 2) + 0.0          # "+ 0.0" turns -0.0 into 0.0


def stamp(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def empty() -> dict:
    return {"schema": 1, "updated_at": None, "stake_gbp": config.STAKE_GBP,
            "summary": _summary([], []), "open": [], "closed": [], "handled_issues": [],
            "rejected_issues": {}, "issues_status": issues_status(True, None, [])}


def issues_status(ok: bool, message: str | None, unanswered: list) -> dict:
    """How the last read of the tracking issues went (shown in the Portfolio view if not ok)."""
    return {"ok": bool(ok), "message": message, "unanswered": sorted(unanswered)}


def empty_history() -> dict:
    return {"schema": 1, "columns": ["date", "total_value", "contributed", "open_count"],
            "rows": []}


def validate(pf, hist=None) -> None:
    """Raise rather than quietly reset the owner's record."""
    if not isinstance(pf, dict) or not all(isinstance(pf.get(k), list)
                                           for k in ("open", "closed", "handled_issues")):
        raise CorruptPortfolio("portfolio.json does not have the expected structure")
    for pos in pf["open"] + pf["closed"]:
        if not isinstance(pos, dict) or not isinstance(pos.get("ticker"), str) \
                or not isinstance(pos.get("units"), (int, float)):
            raise CorruptPortfolio("portfolio.json holds a damaged position")
    if hist is not None and (not isinstance(hist, dict) or not isinstance(hist.get("rows"), list)):
        raise CorruptPortfolio("portfolio_history.json does not have the expected structure")
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in pf["handled_issues"]):
        raise CorruptPortfolio("portfolio.json holds a damaged list of handled issues")
    # Added after the first release: absent in older files, so filled in rather than refused.
    if not isinstance(pf.get("rejected_issues"), dict):
        pf["rejected_issues"] = {}
    if not isinstance(pf.get("issues_status"), dict):
        pf["issues_status"] = issues_status(True, None, [])


def find_open(pf: dict, ticker: str) -> dict | None:
    return next((p for p in pf["open"] if p["ticker"] == ticker), None)


def completed_close(quote: Quote | None, ticker: str, now: datetime):
    """(date, price) of the last completed bar if it is at most 10 days old, else None."""
    if quote is None:
        return None
    bars = drop_incomplete(quote.bars, ticker, now)
    if not bars:
        return None
    day, price = bars[-1]
    if price is None or price <= 0 or (now.date() - day).days > config.MAX_PRICE_AGE_DAYS:
        return None
    return day, price


def _newest_raw(quote: Quote) -> date | None:
    days = [d for d, _ in quote.bars] + [d for d, _ in quote.splits]
    return max(days) if days else None


def apply_splits(pos: dict, quote: Quote) -> None:
    """Yahoo restates Close for splits, so units and entry price must follow."""
    through = date.fromisoformat(pos["splits_through"])
    for day, ratio in sorted(quote.splits):
        if day > through and ratio and ratio > 0 and ratio != 1:
            pos["units"] = round(pos["units"] * ratio, 8)
            pos["entry_price"] = pos["entry_price"] / ratio
            pos["price"] = pos["price"] / ratio
            pos["splits"].append({"date": day.isoformat(), "ratio": ratio})
    newest = _newest_raw(quote)
    if newest and newest > through:
        pos["splits_through"] = newest.isoformat()


def _value(pos: dict, price_key="price", fx_key="fx") -> float:
    divisor = split_unit(pos["currency"])[1]
    return pos["units"] * pos[price_key] / divisor * pos[fx_key]


def _effects(pos: dict, price: float, value: float) -> dict:
    """Displayed figures that add up to the penny.

    Profit is the rounded value less the cost; the currency effect is the rounded profit less
    the rounded share-price effect. So value - cost = profit and price effect + currency
    effect = profit hold exactly for the numbers on screen, at the cost of the currency
    effect absorbing up to half a penny of rounding.
    """
    cost = pos["cost_gbp"]
    pnl = money(money(value) - cost)
    price_effect = money(cost * (price / pos["entry_price"] - 1))
    return {"pnl_gbp": pnl, "pnl_pct": round(pnl / cost, 4) + 0.0,
            "price_effect_gbp": price_effect,
            "fx_effect_gbp": money(pnl - price_effect)}


def _derive(pos: dict) -> None:
    value = _value(pos)
    pos["value_gbp"] = money(value)
    pos.update(_effects(pos, pos["price"], value))


def entry_price_suspect(quote: Quote | None, ticker: str, now: datetime) -> bool:
    """True if the last completed close is over 3x, or under a third of, the close before it.

    Both closes come from one download, so Yahoo has already restated them for splits. With
    no earlier close there is nothing to compare, and the price is accepted.
    """
    if quote is None or completed_close(quote, ticker, now) is None:
        return False
    bars = [b for b in drop_incomplete(quote.bars, ticker, now) if b[1] is not None and b[1] > 0]
    if len(bars) < 2:
        return False
    ratio = bars[-1][1] / bars[-2][1]
    return ratio > config.GLITCH_RATIO or ratio < 1 / config.GLITCH_RATIO


def open_position(pf: dict, ticker: str, name: str, quote: Quote | None, rates: Rates,
                  now: datetime, issue: int) -> dict | None:
    """Add a £500 position at the last completed close. None if no price or FX is available."""
    latest = completed_close(quote, ticker, now)
    if latest is None or not quote.currency:
        return None
    major, divisor = split_unit(quote.currency)
    fx = rates.get(major)
    if fx is None or fx <= 0:
        return None
    day, price = latest
    pos = {
        "id": f"{ticker}-{issue}", "ticker": ticker, "name": name, "currency": quote.currency,
        "opened_at": stamp(now), "open_issue": issue,
        "entry_price": price, "entry_price_date": day.isoformat(), "entry_fx": fx,
        "units": round(config.STAKE_GBP / (price / divisor * fx), 8),
        "cost_gbp": config.STAKE_GBP,
        "price": price, "price_date": day.isoformat(), "fx": fx,
        "price_state": "ok", "stale_runs": 0, "suspect_runs": 0,
        "splits_through": (_newest_raw(quote) or day).isoformat(), "splits": [],
        "in_universe": True, "rank": None, "score": None,
    }
    _derive(pos)
    pf["open"].append(pos)
    return pos


def _is_suspect(pos: dict, price: float) -> bool:
    ratio = price / pos["price"]
    return ratio > config.GLITCH_RATIO or ratio < 1 / config.GLITCH_RATIO


def revalue(pos: dict, quote: Quote | None, rates: Rates, now: datetime) -> None:
    """Mark one open position to the last completed close. Never closes it."""
    if quote is not None:
        apply_splits(pos, quote)
    latest = completed_close(quote, pos["ticker"], now)
    fx = rates.get(split_unit(pos["currency"])[0])
    same_currency = quote is not None and quote.currency == pos["currency"]
    if latest is None or fx is None or fx <= 0 or not same_currency:
        pos["price_state"] = "stale"
        pos["stale_runs"] = int(pos.get("stale_runs") or 0) + 1
    else:
        day, price = latest
        pos["stale_runs"] = 0
        suspect = _is_suspect(pos, price)
        if suspect:
            pos["suspect_runs"] = int(pos.get("suspect_runs") or 0) + 1
        if suspect and pos["suspect_runs"] < config.SUSPECT_RUNS_TO_ACCEPT:
            pos["price_state"] = "suspect"
        else:
            pos.update(price=price, price_date=day.isoformat(), fx=fx,
                       price_state="ok", suspect_runs=0)
    _derive(pos)


def set_standing(pos: dict, in_universe: bool, standing) -> None:
    """`standing` is (rank, score) from the latest scores, or None if not scored."""
    pos["in_universe"] = bool(in_universe)
    pos["rank"], pos["score"] = standing if (in_universe and standing) else (None, None)


def close_position(pf: dict, ticker: str, quote: Quote | None, rates: Rates, now: datetime,
                   issue: int) -> tuple[dict, bool] | None:
    """Close at the last completed close, or at the last stored mark if there is none.

    Returns (closed record, used_stored_mark), or None if the ticker is not open.
    """
    pos = find_open(pf, ticker)
    if pos is None:
        return None
    if quote is not None:
        apply_splits(pos, quote)
    latest = completed_close(quote, ticker, now)
    fx = rates.get(split_unit(pos["currency"])[0])
    usable = (latest is not None and fx is not None and fx > 0
              and quote.currency == pos["currency"] and not _is_suspect(pos, latest[1]))
    if usable:
        price, day, rate = latest[1], latest[0].isoformat(), fx
    else:
        price, day, rate = pos["price"], pos["price_date"], pos["fx"]
    closed = {k: pos[k] for k in ("id", "ticker", "name", "currency", "opened_at", "open_issue",
                                  "entry_price", "entry_price_date", "entry_fx", "units",
                                  "cost_gbp")}
    closed.update(closed_at=stamp(now), close_issue=issue, exit_price=price,
                  exit_price_date=day, exit_fx=rate)
    proceeds = _value(closed, "exit_price", "exit_fx")
    closed["proceeds_gbp"] = money(proceeds)
    closed.update(_effects(closed, price, proceeds))
    closed["splits"] = list(pos["splits"])
    pf["open"].remove(pos)
    pf["closed"].append(closed)
    return closed, not usable


def _summary(open_positions: list, closed_positions: list) -> dict:
    """Totals are sums of the rounded position figures, so the screen always adds up:

    open_value = sum of value_gbp; closed_proceeds = sum of proceeds_gbp;
    total_value = open_value + closed_proceeds; pnl = total_value - contributed
                = realised + unrealised = sum of every position's pnl_gbp.
    """
    open_value = money(sum(money(_value(p)) for p in open_positions))
    open_cost = money(sum(p["cost_gbp"] for p in open_positions))
    proceeds = money(sum(money(_value(p, "exit_price", "exit_fx")) for p in closed_positions))
    closed_cost = money(sum(p["cost_gbp"] for p in closed_positions))
    contributed = money(open_cost + closed_cost)
    total = money(open_value + proceeds)
    realised, unrealised = money(proceeds - closed_cost), money(open_value - open_cost)
    pnl = money(realised + unrealised)
    return {"open_count": len(open_positions), "closed_count": len(closed_positions),
            "contributed": contributed, "open_value": open_value,
            "closed_proceeds": proceeds, "total_value": total,
            "pnl": pnl,
            "pnl_pct": (round(pnl / contributed, 4) + 0.0) if contributed > 0 else None,
            "realised": realised, "unrealised": unrealised}


def finish(pf: dict, now: datetime) -> dict:
    """Refresh totals and the timestamp after any change."""
    pf["schema"] = 1
    pf["stake_gbp"] = config.STAKE_GBP
    pf["updated_at"] = stamp(now)
    pf["summary"] = _summary(pf["open"], pf["closed"])
    pf["handled_issues"] = pf["handled_issues"][-config.HANDLED_ISSUES_KEPT:]
    newest = {str(n) for n in pf["handled_issues"]}
    rejected = [k for k in (pf.get("rejected_issues") or {}) if k in newest]
    rejected = sorted(rejected, key=int)[-config.REJECTED_RESULTS_KEPT:]
    pf["rejected_issues"] = {k: pf["rejected_issues"][k] for k in rejected}
    pf.setdefault("issues_status", issues_status(True, None, []))
    return pf


def mark_handled(pf: dict, issue: int, rejected: dict | None = None) -> None:
    """Record that a decision was made about this issue, so it can never act again.

    `rejected` is the small result of a request that changed nothing (duplicate, unknown
    ticker, not open, suspect price); it is kept so the same reply can be sent again.
    """
    if issue not in pf["handled_issues"]:
        pf["handled_issues"].append(issue)
    if rejected is not None:
        pf.setdefault("rejected_issues", {})[str(issue)] = rejected


def upsert_history(hist: dict, pf: dict, now: datetime) -> dict:
    """One row per UTC date. Nothing is written before the first position exists."""
    summary = pf["summary"]
    if summary["contributed"] <= 0:
        return hist
    day = now.date().isoformat()
    row = [day, summary["total_value"], summary["contributed"], summary["open_count"]]
    rows = [r for r in hist["rows"] if r and r[0] != day] + [row]
    rows.sort(key=lambda r: r[0])
    hist["rows"] = rows
    hist["schema"] = 1
    hist["columns"] = ["date", "total_value", "contributed", "open_count"]
    return hist
