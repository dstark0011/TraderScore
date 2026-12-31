"""PURE. Issue title parsing and reply text. Replies never echo a raw title or body."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .markets import split_unit
from .tickers import is_valid

_TITLE_RE = re.compile(r"(track|untrack) (\S{1,16})", re.I)
_PRINTABLE_ASCII = re.compile(r"[\x20-\x7e]*")


@dataclass(frozen=True)
class Command:
    action: str      # "track" or "untrack"
    ticker: str


def parse_title(title) -> Command | None:
    """The strict command grammar: `track` or `untrack`, spaces, one valid ticker, nothing else.

    Anything else is not a command, and the caller leaves such an issue completely alone.
    """
    if not isinstance(title, str) or len(title) > 200:
        return None
    if any(ord(ch) < 32 or ord(ch) > 126 for ch in title):
        return None                       # control and non-ASCII characters are refused
    text = re.sub(r" +", " ", title).strip()
    match = _TITLE_RE.fullmatch(text)
    if not match:
        return None
    ticker = match.group(2).upper()
    if not is_valid(ticker):
        return None
    return Command(match.group(1).lower(), ticker)


def safe_name(name) -> str:
    """A company name with Markdown special characters, @ and control characters removed."""
    text = "".join(ch for ch in str(name or "") if ch.isprintable())
    text = re.sub(r"[@`*_~\[\]<>#|!\\(){}:/]", "", text)
    return " ".join(text.split())[:80]


def gbp(amount: float, signed: bool = False) -> str:
    sign = ("+" if amount > 0 else "\u2212" if amount < 0 else "") if signed \
        else ("\u2212" if amount < 0 else "")
    return f"{sign}\u00a3{abs(amount):,.2f}"


def pct(fraction: float) -> str:
    sign = "+" if fraction > 0 else "\u2212" if fraction < 0 else ""
    return f"{sign}{abs(fraction) * 100:.2f}%"


def price_text(price: float, currency: str) -> str:
    major, divisor = split_unit(currency)
    code = re.sub(r"[^A-Za-z]", "", str(currency))[:4]
    if major == "GBP" and divisor == 100:
        return f"{price:,.2f}".rstrip("0").rstrip(".") + "p"
    return f"{price:,.2f} {code}"


_NOTE = "No real money is involved. This is a paper record from a model, not advice."


def reply_text(result: dict) -> str:
    """Fixed templates. Inserted values: validated ticker, cleaned name, numbers and dates."""
    kind = result.get("outcome")
    ticker = result.get("ticker")
    tick = f"`{ticker}`" if is_valid(ticker) else "That ticker"
    if kind == "opened":
        return (f"Opened a simulated {gbp(result['cost_gbp'])} position in {tick} "
                f"({safe_name(result['name'])}).\n\n"
                f"Entry price {price_text(result['price'], result['currency'])}, the close of "
                f"{result['price_date']}. Units: {result['units']:.8f}.\n\n{_NOTE}")
    if kind == "closed":
        lines = [f"Closed the simulated position in {tick} ({safe_name(result['name'])}).",
                 f"Exit price {price_text(result['price'], result['currency'])}, the close of "
                 f"{result['price_date']}. Proceeds {gbp(result['proceeds_gbp'])}; result "
                 f"{gbp(result['pnl_gbp'], signed=True)} ({pct(result['pnl_pct'])}) on "
                 f"{gbp(result['cost_gbp'])}."]
        if result.get("used_mark"):
            lines.append("No newer usable price was available, so the last stored value "
                         "was used.")
        lines.append(_NOTE)
        return "\n\n".join(lines)
    if kind == "duplicate":
        return f"{tick} is already being tracked, so nothing was changed."
    if kind == "unknown_ticker":
        return (f"{tick} is not in the TraderScore company list, so no position was opened. "
                "Use the ticker exactly as the app shows it, for example `NXT.L`.")
    if kind == "not_open":
        return f"{tick} is not being tracked, so there was nothing to close."
    if kind == "unavailable":
        return (f"A price or exchange rate for {tick} is not available at the moment. "
                "This request stays open and will be tried again at the next daily run.")
    if kind == "price_suspect":
        return (f"The latest price for {tick} looks wrong: it is more than three times, or less "
                "than a third of, the close before it. No position was opened. Try again after "
                "the next daily run.")
    return "This request was already dealt with at an earlier run, so nothing was changed."
