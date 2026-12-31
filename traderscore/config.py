"""Every constant in one place. PURE: no network, no clock."""
from __future__ import annotations

MIN_MCAP_GBP = 1e9
MAX_MCAP_GBP = 15e12
MAX_NET_DEBT_EBITDA = 3.0

W_QUALITY, W_VALUE, W_MOMENTUM = 0.40, 0.35, 0.25

MIN_SECTOR_GROUP = 20
NEUTRAL = 50.0

PROVISIONAL_BELOW = 0.80
MIN_PRICE_COVERAGE = 0.70
MIN_SCORED_TO_PUBLISH = 30

FUND_REFRESH_DAYS = 7
EXCLUDED_REFRESH_DAYS = 60
FUND_MAX_AGE_DAYS = 45
FAIL_WAIT_DAYS = 1
FAIL_WAIT_DAYS_REPEATED = 14
FAIL_REPEATED_AFTER = 3

REFRESH_CAP_NORMAL = 400
REFRESH_CAP_BOOTSTRAP = 900
REFRESH_TIME_BUDGET_S = 4200
MAX_REFRESH_INPUT = 2000
SAVE_EVERY = 100

STAKE_GBP = 500.0
HISTORY_TOP_N = 50
HISTORY_SNAPSHOTS = 60
TOP_N = 10
STREAK_CAP = 61
HANDLED_ISSUES_KEPT = 500
REJECTED_RESULTS_KEPT = 50      # replies to refused requests that can be re-sent word for word

PRICE_LOOKBACK_DAYS = 410
MAX_PRICE_AGE_DAYS = 10
CLOSE_GRACE_MINUTES = 45
MCAP_FACTOR_RANGE = (0.2, 5.0)
UNIT_RATIO_RANGE = (0.02, 50.0)
GLITCH_RATIO = 3.0
SUSPECT_RUNS_TO_ACCEPT = 3
STALE_RUNS_WARNING = 10

# A currency with no rate makes the whole run provisional when at least this many companies,
# or this share of the universe, depend on it. Smaller gaps are per-company `no_fx`.
FX_GAP_MIN_COMPANIES = 20
FX_GAP_MIN_SHARE = 0.02
QUOTE_LOOKBACK_DAYS = 30
QUOTE_MARGIN_DAYS = 5

FX_MAX_JUMP = 0.25
FX_JUMP_CHECK_DAYS = 30
FX_CACHE_MAX_DAYS = 7

# suffix -> (IANA timezone, local close "HH:MM")
EXCHANGES: dict[str, tuple[str, str]] = {
    "": ("America/New_York", "16:00"),
    ".L": ("Europe/London", "16:35"),
    ".IR": ("Europe/Dublin", "16:30"),
    ".PA": ("Europe/Paris", "17:35"),
    ".AS": ("Europe/Amsterdam", "17:35"),
    ".BR": ("Europe/Brussels", "17:35"),
    ".LS": ("Europe/Lisbon", "16:35"),
    ".MI": ("Europe/Rome", "17:35"),
    ".MC": ("Europe/Madrid", "17:35"),
    ".DE": ("Europe/Berlin", "17:35"),
    ".SW": ("Europe/Zurich", "17:30"),
    ".ST": ("Europe/Stockholm", "17:30"),
    ".CO": ("Europe/Copenhagen", "17:00"),
    ".HE": ("Europe/Helsinki", "18:30"),
    ".OL": ("Europe/Oslo", "16:30"),
    ".WA": ("Europe/Warsaw", "17:05"),
    ".VI": ("Europe/Vienna", "17:35"),
    ".AT": ("Europe/Athens", "17:20"),
    ".T": ("Asia/Tokyo", "15:30"),
    ".HK": ("Asia/Hong_Kong", "16:10"),
    ".SI": ("Asia/Singapore", "17:16"),
    ".AX": ("Australia/Sydney", "16:12"),
}

REGIONS = ("UK", "US", "Europe", "Asia-Pacific")

# index key -> (region, accepted minimum, accepted maximum, Wikipedia page title)
# Listed in region-priority order (UK, US, Europe, Asia-Pacific) for de-duplication.
INDICES: dict[str, tuple[str, int, int, str]] = {
    "ftse100": ("UK", 95, 105, "FTSE_100_Index"),
    "ftse250": ("UK", 235, 260, "FTSE_250_Index"),
    "sp500": ("US", 480, 520, "List_of_S%26P_500_companies"),
    "stoxx600": ("Europe", 560, 620, "STOXX_Europe_600"),
    "nikkei225": ("Asia-Pacific", 215, 235, "Nikkei_225"),
    "hsi": ("Asia-Pacific", 60, 110, "Hang_Seng_Index"),
    "sti": ("Asia-Pacific", 28, 32, "Straits_Times_Index"),
    "asx200": ("Asia-Pacific", 180, 210, "S%26P/ASX_200"),
}
INDEX_NAMES = {
    "ftse100": "FTSE 100", "ftse250": "FTSE 250", "sp500": "S&P 500",
    "stoxx600": "STOXX Europe 600", "nikkei225": "Nikkei 225", "hsi": "Hang Seng",
    "sti": "Straits Times", "asx200": "S&P/ASX 200",
}
WIKI_BASE = "https://en.wikipedia.org/wiki/"
WIKI_USER_AGENT = "TraderScore/1.0 (personal research project; python-requests)"

PRE_EXCLUDE_WORDS = (
    "bank", "insurance", "financial", "real estate", "investment",
    "closed end", "asset manage", "private equity",
)

YAHOO_EXCLUDED_SECTORS = ("Financial Services", "Real Estate")
YAHOO_EXCLUDED_INDUSTRY_PREFIXES = (
    "REIT", "Asset Management", "Banks", "Insurance", "Shell Companies",
)

FX_CURRENCIES = (
    "USD", "EUR", "CHF", "SEK", "DKK", "NOK", "PLN", "CZK", "JPY", "HKD",
    "CNY", "SGD", "AUD", "NZD", "CAD", "ILS", "ZAR", "INR", "KRW", "TWD",
)

# metric -> (low, high); None means unbounded on that side. Bounds are inclusive.
METRIC_BOUNDS: dict[str, tuple[float | None, float | None]] = {
    "roe": (-1.0, 2.0),
    "roa": (-0.5, 0.6),
    "op_margin": (-1.0, 0.9),
    "cash_conv": (0.0, 5.0),
    "fcf_yield": (None, 0.35),
    "earn_yield": (-1.0, 0.35),
    "ebitda_ev": (None, 0.60),
    "mom_12_1": (-0.95, 10.0),
    "mom_6": (-0.95, 10.0),
}
CASH_CONV_CAP = 2.0
ONE_OFF_CASH_MULTIPLE = 1.5
SUSPECT_OUT_OF_RANGE = 3

RANKED_METRICS = (
    "roe", "roa", "op_margin", "cash_conv",
    "fcf_yield", "earn_yield", "ebitda_ev",
    "mom_12_1", "mom_6",
)

GITHUB_API = "https://api.github.com"
