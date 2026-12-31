import pytest

from traderscore.commands import Command, parse_title, price_text, reply_text, safe_name


@pytest.mark.parametrize("title, expected", [
    ("track NXT.L", Command("track", "NXT.L")),
    ("TRACK nxt.l", Command("track", "NXT.L")),
    ("  Track   aapl  ", Command("track", "AAPL")),
    ("untrack BRK-B", Command("untrack", "BRK-B")),
    ("UnTrack 0005.hk", Command("untrack", "0005.HK")),
    ("track 543A.T", Command("track", "543A.T")),
])
def test_parse_accepts(title, expected):
    assert parse_title(title) == expected


@pytest.mark.parametrize("title", [
    "track", "track ", "untrack", "", "   ", None, 42,
    "track NXT.L please", "please track NXT.L", "track NXT.L AAPL",
    "track A;ls", "track $(reboot)", "track `id`", "track AAPL;rm -rf /", "track AAPL|cat",
    "track ../../etc", "track AAPL\nuntrack MSFT", "track\tAAPL", "track AAPL\x00",
    "track \U0001F680", "track AAPL\U0001F680", "tr\u0430ck AAPL", "track N\u00c9T.L",
    "track AAPL.XX", "track " + "A" * 17, "track <script>", "tracks AAPL", "trackAAPL",
    "track @someone", "retrack AAPL", "track ${{github.token}}",
])
def test_parse_rejects(title):
    assert parse_title(title) is None


@pytest.mark.parametrize("title", [
    "Track page is slow", "track record of the model", "Untrack whatever this is",
    "tracking is broken", "track", "untrack NXT.L now", "track: NXT.L", "track NXT.L.",
])
def test_ordinary_issues_that_mention_tracking_are_not_commands(title):
    # Decision C: only the exact grammar is a command; the sweep leaves anything else alone.
    assert parse_title(title) is None


def test_safe_name():
    assert safe_name("NEXT plc") == "NEXT plc"
    assert safe_name("@octocat **bold** [x](http://evil) `code` <b>") == \
        "octocat bold xhttpevil code b"
    assert safe_name("A\nB\x00C") == "ABC"
    assert safe_name(None) == ""
    assert len(safe_name("x" * 500)) == 80


def test_price_text():
    assert price_text(12345.0, "GBp") == "12,345p"
    assert price_text(987.5, "GBX") == "987.5p"
    assert price_text(220.0, "USD") == "220.00 USD"
    assert price_text(1.0, "U$D`@") == "1.00 UD"


OPENED = {"outcome": "opened", "ticker": "NXT.L", "name": "NEXT plc", "cost_gbp": 500.0,
          "price": 12345.0, "currency": "GBp", "price_date": "2026-12-28",
          "units": 4.05022276}
CLOSED = {"outcome": "closed", "ticker": "ABC", "name": "Example Corp", "cost_gbp": 500.0,
          "price": 220.0, "currency": "USD", "price_date": "2026-12-14",
          "proceeds_gbp": 542.67, "pnl_gbp": 42.67, "pnl_pct": 0.0853, "used_mark": False}
ALL_RESULTS = [OPENED, CLOSED, dict(CLOSED, used_mark=True, pnl_gbp=-12.5, pnl_pct=-0.025),
               {"outcome": "duplicate", "ticker": "NXT.L"},
               {"outcome": "unknown_ticker", "ticker": "ZZZZ"},
               {"outcome": "not_open", "ticker": "ABC"},
               {"outcome": "unavailable", "ticker": "ABC"},
               {"outcome": "price_suspect", "ticker": "ABC"},
               {"outcome": "handled"}]


def test_reply_contents():
    text = reply_text(OPENED)
    assert "`NXT.L`" in text and "NEXT plc" in text and "12,345p" in text
    assert "4.05022276" in text and "2026-12-28" in text and "\u00a3500.00" in text
    assert "No real money" in text
    text = reply_text(CLOSED)
    assert "`ABC`" in text and "220.00 USD" in text and "\u00a3542.67" in text
    assert "+\u00a342.67" in text and "+8.53%" in text
    assert "last stored value" not in text
    text = reply_text(ALL_RESULTS[2])
    assert "last stored value" in text and "\u2212\u00a312.50" in text and "\u22122.50%" in text
    assert "already being tracked" in reply_text(ALL_RESULTS[3])
    assert "`ZZZZ`" in reply_text(ALL_RESULTS[4])
    assert "nothing to close" in reply_text(ALL_RESULTS[5])
    assert "stays open" in reply_text(ALL_RESULTS[6])
    text = reply_text(ALL_RESULTS[7])
    assert "`ABC`" in text and "looks wrong" in text and "next daily run" in text
    assert "No position was opened" in text
    assert "already dealt with" in reply_text(ALL_RESULTS[8])


HOSTILE = "track $(curl evil) @everyone **x** <img src=x>"


def test_reply_never_echoes_raw_title_or_live_mention():
    for base in ALL_RESULTS:
        result = dict(base, title=HOSTILE, body=HOSTILE)
        if "name" in result:
            result["name"] = "@octocat [link](http://evil) `x` **Evil** <b>Corp</b>"
        text = reply_text(result)
        assert "@" not in text
        assert "$(curl" not in text and "evil)" not in text and "<img" not in text
        assert "**" not in text and "](" not in text and "<b>" not in text


def test_reply_with_invalid_ticker_does_not_print_it():
    text = reply_text({"outcome": "duplicate", "ticker": "A;rm -rf @x"})
    assert "rm -rf" not in text and "@" not in text and text.startswith("That ticker")
    assert "@" not in reply_text({"outcome": "something else", "ticker": "@x"})
