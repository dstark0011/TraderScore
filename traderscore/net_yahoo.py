"""NETWORK. The only module that imports yfinance."""
from __future__ import annotations

import logging
import math
import random
import time
from datetime import date, datetime, timedelta, timezone

from .markets import PriceFrame, Quote

log = logging.getLogger(__name__)

BATCH = 50
BATCH_PAUSE_S = 2
RETRY_BATCH = 25
RETRY_WAIT_S = 30
INFO_PAUSE_S = 1.0
INFO_JITTER_S = 0.5
RATE_LIMIT_WAITS_S = (60, 180, 420)
MAX_CONSECUTIVE_FAILURES = 15
FX_LOOKBACK_DAYS = 15


class RateLimited(Exception):
    """Yahoo kept refusing requests after every wait."""


class RefreshStopped(Exception):
    """Too many consecutive failures; stop asking."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _load_yfinance():
    import yfinance
    return yfinance


def _is_rate_limit(yf, exc: Exception) -> bool:
    kind = getattr(getattr(yf, "exceptions", None), "YFRateLimitError", None)
    return (kind is not None and isinstance(exc, kind)) \
        or type(exc).__name__ == "YFRateLimitError"


def _series(frame, column: str) -> list:
    """[(date, float)] from one column, skipping NaN rows (markets have different holidays)."""
    if frame is None or column not in getattr(frame, "columns", ()):
        return []
    out = []
    for stamp, value in frame[column].items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            out.append((stamp.date() if hasattr(stamp, "date") else stamp, number))
    out.sort(key=lambda item: item[0])
    return out


def _splits(frame) -> list:
    return [(day, ratio) for day, ratio in _series(frame, "Stock Splits") if ratio > 0]


def _to_price_frame(frame) -> PriceFrame | None:
    close = _series(frame, "Close")
    if not close:
        return None
    adj = _series(frame, "Adj Close") or list(close)
    return PriceFrame(close=close, adj_close=adj, splits=_splits(frame))


class YahooClient:
    def __init__(self, yf=None, sleep=time.sleep, clock=_utc_now, rng=random.random):
        self.yf = yf if yf is not None else _load_yfinance()
        self.sleep = sleep
        self.clock = clock
        self.rng = rng
        self.consecutive_failures = 0
        try:
            self.yf.config.network.retries = 2
        except Exception:                                  # noqa: BLE001 - optional setting
            log.warning("could not set the yfinance retry count")

    # ---- prices -------------------------------------------------------------------------
    def _download(self, batch: list[str], start: date) -> dict[str, PriceFrame]:
        try:
            data = self.yf.download(batch, start=start.isoformat(), interval="1d",
                                    auto_adjust=False, actions=True, group_by="ticker",
                                    threads=4, progress=False)
        except Exception as exc:                           # noqa: BLE001 - batch is retried
            log.warning("price download failed for %d tickers: %s", len(batch), exc)
            return {}
        out: dict[str, PriceFrame] = {}
        if data is None or len(data) == 0:
            return out
        columns = data.columns
        grouped = getattr(columns, "nlevels", 1) > 1
        for ticker in batch:
            try:
                if grouped:
                    if ticker not in columns.get_level_values(0):
                        continue
                    part = data[ticker]
                elif len(batch) == 1:
                    part = data
                else:
                    continue
                frame = _to_price_frame(part)
            except Exception as exc:                       # noqa: BLE001 - one bad ticker
                log.warning("%s: could not read prices: %s", ticker, exc)
                continue
            if frame is not None:
                out[ticker] = frame
        return out

    def fetch_prices(self, tickers: list[str], start: date) -> dict[str, PriceFrame]:
        tickers = list(dict.fromkeys(tickers))
        out: dict[str, PriceFrame] = {}
        for i in range(0, len(tickers), BATCH):
            if i:
                self.sleep(BATCH_PAUSE_S)
            out.update(self._download(tickers[i:i + BATCH], start))
        missing = [t for t in tickers if t not in out]
        if missing:
            self.sleep(RETRY_WAIT_S)
            for i in range(0, len(missing), RETRY_BATCH):
                if i:
                    self.sleep(BATCH_PAUSE_S)
                out.update(self._download(missing[i:i + RETRY_BATCH], start))
        return out

    def fetch_fx(self, currencies) -> dict[str, tuple[float, date]]:
        """{ccy: (units of ccy per pound, bar date)} from GBPxxx=X; last bar before today (UTC)."""
        today = self.clock().date()
        wanted = sorted({c for c in currencies if c and c != "GBP"})
        symbols = {f"GBP{c}=X": c for c in wanted}
        frames = self.fetch_prices(list(symbols), today - timedelta(days=FX_LOOKBACK_DAYS))
        out: dict[str, tuple[float, date]] = {}
        for symbol, frame in frames.items():
            bars = [bar for bar in frame.close if bar[0] < today and bar[1] > 0]
            if bars:
                out[symbols[symbol]] = (bars[-1][1], bars[-1][0])
        return out

    # ---- fundamentals -------------------------------------------------------------------
    def _note(self, ok: bool) -> None:
        self.consecutive_failures = 0 if ok else self.consecutive_failures + 1
        if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
            raise RefreshStopped(f"{self.consecutive_failures} consecutive failures")

    def fetch_info(self, ticker: str) -> dict:
        """`info` for one ticker, {} on failure. Sequential, with a pause before each request.

        A rate limit waits 60, 180 then 420 s on the same ticker, then raises RateLimited.
        Any other error is that ticker's failure (the cache counts them across runs).
        15 consecutive failed tickers of any kind raise RefreshStopped.
        """
        limited = 0
        while True:
            self.sleep(INFO_PAUSE_S + self.rng() * INFO_JITTER_S)
            try:
                info = self.yf.Ticker(ticker).info
            except Exception as exc:                       # noqa: BLE001 - classified below
                if _is_rate_limit(self.yf, exc):
                    if limited >= len(RATE_LIMIT_WAITS_S):
                        raise RateLimited(ticker) from exc
                    self.sleep(RATE_LIMIT_WAITS_S[limited])
                    limited += 1
                    continue
                log.warning("%s: info failed: %s", ticker, exc)
                self._note(False)
                return {}
            info = info if isinstance(info, dict) else {}
            self._note(info.get("quoteType") is not None or info.get("marketCap") is not None)
            return info

    # ---- one quote, for the paper portfolio ---------------------------------------------
    def fetch_quote(self, ticker: str, start: date) -> Quote | None:
        """Raw daily closes, splits and the currency Yahoo states. None if unavailable."""
        try:
            handle = self.yf.Ticker(ticker)
            frame = handle.history(start=start.isoformat(), interval="1d", auto_adjust=False,
                                   actions=True)
            meta = handle.history_metadata or {}
        except Exception as exc:                           # noqa: BLE001 - reported as no price
            log.warning("%s: quote failed: %s", ticker, exc)
            return None
        bars = _series(frame, "Close")
        currency = meta.get("currency") if isinstance(meta, dict) else None
        if not bars or not isinstance(currency, str) or not currency:
            return None
        return Quote(currency=currency, bars=bars, splits=_splits(frame))
