"""PURE. Movement of today's ranking against stored daily snapshots."""
from __future__ import annotations

from . import MODEL_VERSION, config


def _usable(history: list[dict], run_date: str, model_version: str) -> list[dict]:
    """Usable snapshots dated before run_date, newest first, at most 60."""
    out = [s for s in history
           if isinstance(s, dict) and isinstance(s.get("date"), str) and s["date"] < run_date
           and s.get("provisional") is False and s.get("model_version") == model_version
           and isinstance(s.get("top"), list)]
    out.sort(key=lambda s: s["date"], reverse=True)
    return out[:config.HISTORY_SNAPSHOTS]


def _ranks(snapshot: dict) -> dict[str, int]:
    return {row[0]: i + 1 for i, row in enumerate(snapshot["top"])
            if isinstance(row, (list, tuple)) and row}


def movement(ranked: list[str], history: list[dict], run_date: str, provisional: bool = False,
             names: dict | None = None, model_version: str = MODEL_VERSION) -> dict:
    """`ranked` is today's tickers in rank order (all scored companies).

    Returns {"previous_run": date|None, "moves": {ticker: move}, "left": [...]} where
    moves covers today's top 10.
    """
    names = names or {}
    top_today = ranked[:config.TOP_N]
    usable = [] if provisional else _usable(history, run_date, model_version)
    if not usable:
        first = {"status": "first", "delta": None, "previous_rank": None,
                 "days_in_top10": None, "first_seen": None}
        return {"previous_run": None, "moves": {t: dict(first) for t in top_today}, "left": []}

    rank_maps = [_ranks(s) for s in usable]
    previous = rank_maps[0]
    moves: dict[str, dict] = {}
    for position, ticker in enumerate(top_today, start=1):
        days, first_seen = 1, run_date
        for snapshot, ranks in zip(usable, rank_maps):
            if ranks.get(ticker, config.TOP_N + 1) > config.TOP_N:
                break
            days += 1
            first_seen = snapshot["date"]
        days = min(days, config.STREAK_CAP)
        before = previous.get(ticker)
        if before is not None and before <= config.TOP_N:
            delta = before - position
            status = "up" if delta > 0 else "down" if delta < 0 else "same"
            moves[ticker] = {"status": status, "delta": delta, "previous_rank": before,
                             "days_in_top10": days, "first_seen": first_seen}
        else:
            moves[ticker] = {"status": "new", "delta": None, "previous_rank": before,
                             "days_in_top10": days, "first_seen": first_seen}

    today_rank = {t: i + 1 for i, t in enumerate(ranked)}
    left = []
    for ticker, before in sorted(previous.items(), key=lambda kv: kv[1]):
        if before <= config.TOP_N and ticker not in top_today:
            left.append({"ticker": ticker, "name": names.get(ticker) or ticker,
                         "previous_rank": before, "rank": today_rank.get(ticker)})
    return {"previous_run": usable[0]["date"], "moves": moves, "left": left}
