# TraderScore design

Status: build specification, version 1.1 (revised after independent testing; changes are listed in section 11). The builder follows this literally. Where a rule here conflicts with taste, the rule wins. Scoring constants live in one file (`config.py`) so they can be changed later.

TraderScore ranks large listed companies worldwide with one model score built from fundamentals and price momentum, publishes a daily top 10, and lets the owner open simulated £500 positions. No real money, no broker, no advice. In all user-visible text use "model score" and "screen result"; never use "buy", "sell", "recommend" (any form), "tip" or "pick".

## 0. Architecture and the decisions that shape it

```
Wikipedia ─► universe ─┐
Yahoo FX  ─► fx ───────┤
Yahoo prices ──────────┼─► pure logic ─► docs/data/*.json ─► phone (static page)
Yahoo info ─► cache ───┘
GitHub issue "track X" ─► pure logic ─► docs/data/portfolio*.json
```

| Decision | Reason |
|---|---|
| Two write domains. The **score job** writes only `data/` and score files; the **portfolio job** writes only `portfolio.json` and `portfolio_history.json`. | A long scoring run never blocks a Track request, and rebases never conflict. |
| The front end reads JSON from `raw.githubusercontent.com` first, then falls back to the copy on Pages. | GitHub documents that commits pushed with `GITHUB_TOKEN` do **not** trigger a branch-based Pages build. Without this, the page would never show new data. |
| The daily workflow also requests a Pages build through the REST API. | Keeps the fallback copy fresh. Once a day only (Pages has a soft limit of 10 builds an hour). |
| Every issue run sweeps **all** open tracking issues, not just the one that triggered it. | A failed or cancelled run is repaired by the next one. |
| Prices are fetched before fundamentals. | If Yahoo starts refusing requests, a complete ranking can still be published from cached fundamentals. |
| Ratios are calculated from raw totals, never taken from `trailingPE`, `trailingEps` or `enterpriseToEbitda`. | Those mix pence/pounds and reporting/trading currencies unpredictably. |
| One company's data can never stop a score run. Cached records are type-checked on load, every divisor is checked first, and an unexpected exception for one company leaves that company unscored (`data_error`). | The fundamentals cache is committed before scoring, so a record that crashed the run would crash it again every day until its weekly refresh. |
| Every issue number is recorded as soon as a decision is made about it, whatever the decision. | A reply that fails leaves the issue open; without the record an old request could act later, in a different situation. |

Python 3.12. Runtime dependencies, pinned in `requirements.txt`: `yfinance==1.9.0`, `pandas` (pin the exact version the builder tests with), `requests`, `beautifulsoup4`, `lxml`. Dev: `pytest`. Nothing else.

## 1. Repository layout

```
DESIGN.md                       this file
README.md                       what it is, setup steps (section 9), limitations, disclaimer
requirements.txt                pinned runtime dependencies
requirements-dev.txt            -r requirements.txt plus pytest
pyproject.toml                  pytest config only (pythonpath=".", testpaths="tests")
.gitignore                      __pycache__, .pytest_cache, .venv, results.json
.gitattributes                  data/*.json and docs/data/** marked linguist-generated
.github/workflows/daily.yml     scheduled scoring, then portfolio valuation
.github/workflows/track.yml     issue-driven paper tracking
.github/workflows/tests.yml     pytest and node tests on code pushes
scripts/commit_push.sh          commit named paths with pull-rebase-push retry
traderscore/__init__.py         MODEL_VERSION = "1.0"
traderscore/__main__.py         command line entry point
traderscore/config.py           every constant: weights, bounds, limits, exchange table
traderscore/tickers.py          PURE exchange symbol -> Yahoo symbol
traderscore/parsers.py          PURE HTML text -> constituent lists
traderscore/universe.py         PURE merge, validation, fallback
traderscore/markets.py          PURE completed-bar and currency-unit rules
traderscore/fx.py               PURE conversion to GBP
traderscore/fundamentals.py     PURE info normalisation, refresh queue
traderscore/metrics.py          PURE per-company metrics and momentum
traderscore/scoring.py          PURE filters, percentiles, pillars, ranking
traderscore/rolling.py          PURE movement against stored history
traderscore/portfolio.py        PURE paper accounting
traderscore/commands.py         PURE issue title parsing and reply text
traderscore/store.py            local JSON read/write (atomic)
traderscore/net_wiki.py         NETWORK Wikipedia
traderscore/net_yahoo.py        NETWORK the only module that imports yfinance
traderscore/net_github.py       NETWORK GitHub REST (issues)
traderscore/pipeline.py         orchestration; network clients are injected
data/universe.json              cached constituents (fallback)
data/fundamentals.json          cached fundamentals, one ticker per line
data/fx.json                    last good FX rates
docs/index.html                 page shell
docs/style.css                  styles
docs/app.js                     DOM and fetching (ES module)
docs/logic.js                   PURE formatting, URL, chart, load-merging and routing helpers (ES module)
docs/fonts/                     self-hosted woff2 files plus OFL.txt
docs/icon.svg                   home-screen icon
docs/manifest.webmanifest       "Add to Home screen" support; no service worker
docs/.nojekyll                  serve files as they are
docs/data/latest.json           top 10 and movement (overwritten)
docs/data/scores.json           all scored companies, compact (overwritten)
docs/data/status.json           coverage and run health (overwritten)
docs/data/portfolio.json        open and closed paper positions (overwritten)
docs/data/portfolio_history.json  daily totals (one short row appended per run day)
docs/data/history/YYYY-MM-DD.json  top 50 of that day (one small new file per run day)
tests/                          see section 8 (`tests/js/` holds the JavaScript tests)
tests/fixtures/                 small hand-made HTML and JSON samples
```

Commit no fake data files, and embed no sample market data in the source under `docs/` or `traderscore/`. The front end must handle missing files (404) as "before the first run". `data/` and `docs/data/` are created by the first run and may only ever hold the files listed above; a test checks the file names, so it stays meaningful after real data has been committed.

Rule: a PURE module must not import `requests`, `yfinance` or any `net_*` module, and must not call `datetime.now()`. The time is always passed in as a timezone-aware UTC `now`. A test enforces this.

## 2. Python package

Types are plain dataclasses or dicts; use type hints. Percentages are stored as fractions (0.153), pillar and total scores as 0-100. "Missing" always means `None`; `NaN`, infinity, strings such as "Infinity", and booleans are converted to `None` on entry by `num(x) -> float | None` in `metrics.py`. The same conversion is applied to every record read back from the committed cache (`fundamentals.sanitise`, section 2.7), because that file can be damaged or edited by hand.

### 2.1 config.py

- `MIN_MCAP_GBP = 1e9`, `MAX_MCAP_GBP = 15e12`, `MAX_NET_DEBT_EBITDA = 3.0`
- `W_QUALITY, W_VALUE, W_MOMENTUM = .40, .35, .25`
- `MIN_SECTOR_GROUP = 20`, `NEUTRAL = 50.0`
- `PROVISIONAL_BELOW = 0.80`, `MIN_PRICE_COVERAGE = 0.70`, `MIN_SCORED_TO_PUBLISH = 30`
- `FUND_REFRESH_DAYS = 7`, `EXCLUDED_REFRESH_DAYS = 60`, `FUND_MAX_AGE_DAYS = 45`
- `REFRESH_CAP_NORMAL = 400`, `REFRESH_CAP_BOOTSTRAP = 900`, `REFRESH_TIME_BUDGET_S = 4200`
- `STAKE_GBP = 500.0`, `HISTORY_TOP_N = 50`
- `FX_GAP_MIN_COMPANIES = 20`, `FX_GAP_MIN_SHARE = 0.02` (section 2.14, step 5)
- `QUOTE_LOOKBACK_DAYS = 30`, `QUOTE_MARGIN_DAYS = 5` (section 5, Splits)
- `HANDLED_ISSUES_KEPT = 500`, `REJECTED_RESULTS_KEPT = 50` (section 6)
- `INDEX_NAMES`: index key -> the name used in status messages
- `EXCHANGES`: suffix -> (IANA timezone, local close time):

| Suffix | Timezone | Close | Suffix | Timezone | Close |
|---|---|---|---|---|---|
| (none) | America/New_York | 16:00 | .ST | Europe/Stockholm | 17:30 |
| .L | Europe/London | 16:35 | .CO | Europe/Copenhagen | 17:00 |
| .IR | Europe/Dublin | 16:30 | .HE | Europe/Helsinki | 18:30 |
| .PA | Europe/Paris | 17:35 | .OL | Europe/Oslo | 16:30 |
| .AS | Europe/Amsterdam | 17:35 | .WA | Europe/Warsaw | 17:05 |
| .BR | Europe/Brussels | 17:35 | .VI | Europe/Vienna | 17:35 |
| .LS | Europe/Lisbon | 16:35 | .AT | Europe/Athens | 17:20 |
| .MI | Europe/Rome | 17:35 | .T | Asia/Tokyo | 15:30 |
| .MC | Europe/Madrid | 17:35 | .HK | Asia/Hong_Kong | 16:10 |
| .DE | Europe/Berlin | 17:35 | .SI | Asia/Singapore | 17:16 |
| .SW | Europe/Zurich | 17:30 | .AX | Australia/Sydney | 16:12 |

### 2.2 tickers.py

`TICKER_RE = ^[A-Z0-9][A-Z0-9-]{0,11}(\.(L|IR|PA|AS|BR|LS|MI|MC|DE|SW|ST|CO|HE|OL|WA|VI|AT|T|HK|SI|AX))?$` (use `re.fullmatch`).

`clean_symbol(raw) -> str`: Unicode NFKC, remove footnote markers such as `[a]`, trim, uppercase; strip trailing dots (`AV.` -> `AV`, `RR.` -> `RR`); collapse whitespace; replace each remaining space, `.` or `/` with `-` (`BT.A` -> `BT-A`, `NOVO B` -> `NOVO-B`).

`to_yahoo(raw, exchange) -> str | None`: cleaned symbol plus suffix. Hong Kong: drop a leading `SEHK:`, digits only, zero-pad to 4. Singapore: drop `SGX:`. Return `None` if the result fails `TICKER_RE`; the caller logs it and counts it.

`stoxx_suffix(main_listing, country) -> str | None`. The table's "Main listing" says just **"Euronext"** for six countries, so country is needed:

| Main listing | Suffix |
|---|---|
| London Stock Exchange | .L |
| Borsa Italiana | .MI |
| Nasdaq Stockholm / Copenhagen / Helsinki | .ST / .CO / .HE |
| SIX Swiss Exchange | .SW |
| Bolsa de Madrid | .MC |
| Frankfurt Stock Exchange (also "Xetra") | .DE |
| Wiener Börse | .VI |
| Warsaw Stock Exchange | .WA |
| Euronext Athens (also "Athens Stock Exchange") | .AT |
| Euronext + France / Netherlands / Belgium / Portugal / Ireland / Norway | .PA / .AS / .BR / .LS / .IR / .OL |

Also accept "Euronext Paris/Amsterdam/Brussels/Lisbon/Dublin" and "Oslo Børs" if Wikipedia becomes more specific. Compare case-insensitively. Test "Euronext Athens" before plain "Euronext". Unknown pair -> `None`, logged.

`OVERRIDES: dict[str, str]`: starts empty; applied last to fix individual symbols Yahoo names differently.

### 2.3 parsers.py

Each takes HTML text and returns `list[Constituent]` with `ticker, name, region, index, wiki_sector`. Use BeautifulSoup with `lxml`. `find_table(soup, required_headers)` returns the first table whose normalised headers (lowercase, footnotes removed) include, by prefix match, all required ones; never use a fixed table position.

| Function | Rule | Accepted count |
|---|---|---|
| `parse_sp500` | headers symbol, security, gics sector | 480-520 |
| `parse_ftse100` | company, ticker, ftse industry | 95-105 |
| `parse_ftse250` | company, ticker, ftse industry | 235-260 |
| `parse_stoxx600` | company, ticker, main listing, country, supersector | 560-620 |
| `parse_nikkei` | every `<li>` whose text contains exactly one `TYO:\s*([0-9][0-9A-Z]{3})\b`; name is the text before the first `(`; normalise non-breaking spaces first | 215-235 |
| `parse_hsi` | ticker, name, sub-index | 60-110 |
| `parse_sti` | stock symbol, company | 28-32 |
| `parse_asx200` | code, company, sector | 180-210 |

Parsers only parse. The count check is in `universe.py`, so small fixtures work.

### 2.4 universe.py

`merge_universe(scraped: dict[index, list | Exception], cached: dict, now) -> Universe`

1. An index is accepted if its count is in range; otherwise use the cached list for that index and record it as `cached` with its date. No cache: record `missing` and continue.
2. De-duplicate by Yahoo ticker. Keep all index names; first region wins in the order UK, US, Europe, Asia-Pacific.
3. `pre_excluded = True` when `wiki_sector`, lowercased, contains any of: `bank`, `insurance`, `financial`, `real estate`, `investment`, `closed end`, `asset manage`, `private equity`; or a UK name contains `investment trust`. This saves hundreds of Yahoo calls.

`data/universe.json`: `{"indices": {"sp500": {"fetched": "2026-12-31", "members": [...]}, ...}}`. Scrape on every score run (8 requests). Rewrite only when members change.

### 2.5 markets.py

- `split_unit(ccy) -> (major, divisor)`: `GBp`, `GBX` -> `("GBP", 100)`; `ZAc` -> `("ZAR", 100)`; `ILA` -> `("ILS", 100)`; otherwise `(ccy, 1)`. This is case-sensitive: `GBp` is pence, `GBP` is pounds.
- `drop_incomplete(series, ticker, now)`: remove the final bar unless `now` is at least 45 minutes after that bar date's local close. **Needed because at 05:40 UTC Tokyo, Hong Kong, Singapore and Sydney are open or just closing**, and because a Track request can arrive in market hours. Also drop bars dated in the future.
- `on_or_before(series, date, max_gap_days=10) -> (date, value) | None`.

### 2.6 fx.py

Yahoo pair used is **`GBPxxx=X`, inverted**. Reason: `JPYGBP=X` is about 0.005 and loses precision when rounded. `Rates` holds `{"USD": gbp_per_unit, ...}` with `"GBP": 1.0` and a date.

- `build_rates(quotes: {ccy: (units_per_gbp, date)}, cached, now)`: reject non-positive or missing quotes, and quotes more than 25% away from the cached value when the cached value is under 30 days old. A rejected currency uses its cached rate if at most 7 days old, otherwise it is absent.
- `to_gbp(amount, ccy, rates) -> float | None`: applies `split_unit` first. For **prices**. Unknown currency -> `None`.
- `major_to_gbp(amount, ccy, rates)`: no pence division. For **market cap and statement totals**, which Yahoo gives in whole units even when `currency` is `GBp`.

Currencies fetched: USD EUR CHF SEK DKK NOK PLN CZK JPY HKD CNY SGD AUD NZD CAD ILS ZAR INR KRW TWD, plus any other trading or financial currency in the cache or an open position.

### 2.7 fundamentals.py

`normalise_info(ticker, info, now) -> FundRecord`. Cached fields, short keys:

| Key | yfinance `info` field | If missing |
|---|---|---|
| `name` | `longName`, then `shortName`, then the Wikipedia name | ticker |
| `country` | `country` | `None`, shown blank |
| `qt` | `quoteType` | treat as not scoreable |
| `sector`, `industry` | `sector`, `industry` | no sector -> unscored `no_sector` |
| `ccy` | `currency` | unscored `no_currency` |
| `fccy` | `financialCurrency` | unscored `no_currency` (never guess) |
| `mcap` | `marketCap` | unscored `no_market_cap`; the same if it is zero, negative or not finite |
| `shares` | `sharesOutstanding` | skip the unit check |
| `px` | `currentPrice`, then `regularMarketPrice` | skip the unit check |
| `px_date` | `regularMarketTime` as a date in the exchange timezone | day before fetch |
| `rev` | `totalRevenue` | skip the EBITDA/revenue check |
| `ebitda` | `ebitda` | unscored `no_ebitda` |
| `fcf` | `freeCashflow` | unscored `no_fcf` |
| `ni` | `netIncomeToCommon` | earnings yield and cash conversion missing |
| `debt` | `totalDebt` | unscored `no_debt_figure` (absence is not proof of zero) |
| `cash` | `totalCash` | treat as 0 (conservative) |
| `roe`, `roa`, `opm` | `returnOnEquity`, `returnOnAssets`, `operatingMargins` | that metric is missing |
| `at` | fetch date | |
| `fail`, `fail_at` | consecutive failures and last failure date | |

An `info` with neither `quoteType` nor `marketCap` counts as a failed fetch: keep the old record's data, increment `fail`. `trailingPE` and `trailingEps` are deliberately unused.

`sanitise(rec) -> dict | None`: applied to every cached record when the cache is loaded. Text fields that are not text become `None`, numeric fields go through `num`, unreadable dates become `None`, `fail` becomes a non-negative integer, and anything that is not a record is dropped (and so fetched again). A sound record is returned unchanged. After this the screen reports a damaged field with the ordinary missing-field reason.

`refresh_queue(universe, cache, now, cap) -> list[ticker]`. Skip pre-excluded tickers. Order: (1) never fetched, ordered by SHA-256 of the ticker so every region and sector fills evenly; (2) due records, oldest first. Due means age >= 7 days, or >= 60 days if Yahoo has already identified it as financial/real estate/non-equity. A failed ticker waits 1 day; after 3 consecutive failures, 14 days. Truncate to `cap`: 900 while fundamentals coverage is under 80%, else 400. With about 1,250 non-excluded tickers and 5 runs a week, weekly refresh needs about 250 a run, so 400 leaves room to catch up.

### 2.8 metrics.py

`current_mcap_gbp(rec, closes, rates)`: `mcap × close_latest / close(on or before px_date)`, converted with `major_to_gbp(..., split_unit(ccy).major)`. Both closes come from the **same** split-adjusted download, so splits cancel. If the factor is outside 0.2-5, return `None` (`price_jump`). This keeps value ratios daily although fundamentals are weekly.

A market cap that is missing, zero, negative or not finite is `no_market_cap`, here as well as in the screen, so it can never be a divisor.

Unit check: `implied = shares × px / divisor`. If `mcap / implied` is over 50 or under 0.02 -> unscored `unit_mismatch`.

**No figure may raise.** Bars whose price is not a finite number above zero are dropped before any use. Every division has a divisor already checked to be finite and above zero (`ni` for cash conversion, market cap for the yields, EV for `ebitda_ev`, the base close for the roll-forward and momentum) or not zero (`ebitda` for net debt). A rate that is missing, zero or not finite is `no_fx`. A metric that comes out as NaN or infinite counts as out of range. `evaluate` therefore returns a reason or finite numbers for any input, and a parametrised test feeds every field zero, negatives, `None`, NaN, infinities, strings, booleans, lists and dicts.

All statement totals below are first converted with `major_to_gbp(x, fccy, rates)`.

| Metric | Formula | Valid range; outside it the metric is missing |
|---|---|---|
| `roe` | as given | -1.0 to 2.0 |
| `roa` | as given | -0.5 to 0.6 |
| `op_margin` | as given | -1.0 to 0.9 |
| `cash_conv` | `fcf / ni`, only if `ni > 0` | 0 to 5; then capped at 2.0 |
| `fcf_yield` | `fcf / mcap` | up to 0.35 |
| `earn_yield` | `ni / mcap` | -1.0 to 0.35 |
| `ebitda_ev` | `ebitda / (mcap + debt - cash)`, only if EV > 0 | up to 0.60 |
| `net_debt_ebitda` | `(debt - cash) / ebitda` | filter only |
| `mom_12_1` | `A(t-1m) / A(t-12m) - 1` | -0.95 to 10 |
| `mom_6` | `A(t) / A(t-6m) - 1` | -0.95 to 10 |

One-off rules, applied before ranking:
- `ni > ebitda` -> the company is **unscored with the reason `one_off_income`**. Profit above EBITDA usually means a disposal gain; earnings feed both the quality and the value pillar, so the numbers cannot be trusted enough to rank. (Version 1 blanked four metrics and flagged the company, but that always left too little data, so the company ended as `insufficient_data` and the explanation never reached the reader.)
- `fcf > 1.5 × ebitda` -> flag `one_off_cash`; set `fcf_yield` and `cash_conv` to missing. Such a company can still be scored, with one neutral component in each pillar.

`momentum(adj_close, now)`: `A` is Yahoo `Adj Close` (dividends and splits included), completed bars only, `t` is the last bar; subtract calendar months and use `on_or_before`. If any one-day ratio in the last 13 months is above 3 or below 1/3, both values are missing and the company is **unscored with the reason `price_glitch`** (momentum requires both values, so it could never be scored anyway; the explicit reason says why). If the last bar is over 10 days before `now` -> unscored `stale_price`.

### 2.9 scoring.py

**Step 1, exclusions and filters.** `screen(...) -> reason | None`; first failure wins, in this order:

1. `excluded_financial`: pre-excluded; or Yahoo sector `Financial Services` or `Real Estate`; or industry starting `REIT`, `Asset Management`, `Banks`, `Insurance` or `Shell Companies`. (This also removes payment companies and exchanges; that is intended.)
2. `not_equity`: `quoteType` is not `EQUITY`.
3. `no_fundamentals`, or `old_fundamentals` when older than 45 days.
4. Missing-field reasons from 2.7 (a market cap of zero or less is `no_market_cap`; a text field that is not text is missing); `no_fx` if a needed rate is absent.
5. `stale_price`, `price_jump`, `unit_mismatch`, `price_glitch`.
6. `suspect_data`: market cap above £15tn; or `ebitda > rev` when `rev` is known; or three or more metrics that were present but out of range.
7. Hard filters: `small_cap` (< £1bn); `negative_ebitda` (<= 0); `negative_fcf` (<= 0); `high_debt` (net debt/EBITDA >= 3.0; net cash passes).
8. `one_off_income`: net income above EBITDA (section 2.8). It comes after the hard filters, so a company that fails one of those reports the plainer reason.
9. `insufficient_data`: see step 3.

`data_error` is not a step: it is the reason given to a company for which the code raised an unexpected exception, either while its metrics were computed (the pipeline catches it) or inside `screen` (`rank_all` catches it). The exception is logged with the ticker, the company is counted under `unscored.data_error` in `status.json`, and the run carries on. It is treated like any other unscored reason and is shown in "Data coverage".

**Step 2, percentiles.** Performed only among companies that passed every filter and the minimum-data rule. For each metric and Yahoo sector, use the sector if at least 20 of its companies have a value for that metric, otherwise all passing companies. With `n` values:
`pct = 100 × (count_lower + 0.5 × (count_equal - 1)) / (n - 1)`; if `n == 1`, 50. Higher is better for every ranked metric. `count_equal` includes the company itself. A missing metric is not in `n`.

**Step 3, components, pillars and minimum data.**
- Quality has three equal components: returns (mean of available `roe` and `roa` percentiles), `op_margin`, `cash_conv`. Need at least 2.
- Value has three equal components: `fcf_yield`, `earn_yield`, `ebitda_ev`. Need at least 2.
- Momentum: mean of `mom_12_1` and `mom_6`. Both required, so companies listed for under 12 months are unscored.
- One permitted missing component scores a **neutral 50**, not "ignore and average the rest", so missing data can never help. Add flag `missing:<component>`.

**Step 4.** `score = .40Q + .35V + .25M`, kept unrounded for ordering and rounded to 1 decimal for output.

**Step 5, one line per company.** Same company, two listings (GOOG/GOOGL, a UK and an Australian line): group by normalised name (lowercase; remove punctuation; remove trailing words `plc inc corp corporation company co ltd limited ag sa se nv spa ab asa oyj as holdings group`; remove `class a/b/c`) **and** the same Yahoo sector. Keep the line with fewest `missing:` flags, then region order UK, US, Europe, Asia-Pacific, then ticker alphabetically. Do this **before** step 2 so duplicates do not distort percentiles. Dropped lines get the reason `duplicate_listing`.

**Step 6, order.** Score descending, then market cap descending, then ticker ascending. Rank 1..n without ties.

### 2.10 rolling.py: see section 4. portfolio.py: see section 5.

### 2.11 commands.py

`parse_title(title) -> Command | None`: trim, collapse runs of spaces, then `re.fullmatch(r"(track|untrack) (\S{1,16})", title, re.I)`; uppercase the ticker; it must match `TICKER_RE`. Otherwise `None`. Reject control and non-ASCII characters. This is the **strict command grammar**: the word `track` or `untrack`, spaces, one token that matches the ticker pattern, and nothing else. A title that does not match it exactly is not a command at all (section 6); there is no "looks like a command" test and no reply about format.

`reply_text(result) -> str`: fixed templates. The only inserted values are the validated ticker (in backticks), a name with Markdown special characters and `@` removed, numbers and dates. Never echo the raw title or body. Outcomes with a template: `opened`, `closed`, `duplicate`, `unknown_ticker`, `not_open`, `price_suspect`, `unavailable`, and a general "already dealt with at an earlier run" text for a handled issue whose stored result is no longer kept.

### 2.12 store.py

`load(path, default)`: missing file -> default; corrupt JSON -> raise for `portfolio*.json` (never silently reset the owner's record), warn and use the default for caches. `save(path, obj)`: `allow_nan=False`, UTF-8, sorted keys, temporary file then `os.replace`. `save_lines` writes `data/fundamentals.json` as valid JSON with one ticker per line, so daily diffs stay small.

### 2.13 Network modules

`net_wiki.fetch(index) -> str`: `requests.get`, timeout 20 s, 3 tries with 2/5 s waits. User-Agent `TraderScore/1.0 (personal research project; python-requests)`. No personal details.

`net_yahoo.YahooClient`, with `sleep` and `clock` injectable:
- `fetch_prices(tickers, start) -> {ticker: PriceFrame}`: `yf.download(batch, start=..., interval="1d", auto_adjust=False, actions=True, group_by="ticker", threads=4, progress=False)`, batches of 50, 2 s pause, start = `now - 410 days`. Drop NaN rows per ticker (each market has different holidays). `PriceFrame` holds `close`, `adj_close`, `splits`. Retry the missing tickers once, in batches of 25, after 30 s.
- `fetch_info(ticker) -> dict`: `yf.Ticker(t).info`, sequential, 1.0 s plus 0-0.5 s random pause. Up to 3 consecutive **general** errors are per-ticker failures; 15 consecutive failures of any kind stop the refresh.
- `YFRateLimitError`: wait 60 s, 180 s, then 420 s, retrying the same ticker. If still refused, raise `RateLimited`; the pipeline stops that phase and carries on with what it has.
- `fetch_quote(ticker, start) -> Quote`: `Ticker(t).history(start=..., auto_adjust=False, actions=True)` and `history_metadata["currency"]`. Used for the portfolio because it states the currency directly.
- `fetch_fx(currencies)`: `GBPxxx=X` through `fetch_prices`, last bar dated before today (UTC).
- Set `YfConfig.network.retries = 2`.

`net_github.GitHubClient(token, repo)`: `list_open_issues(creator)`, `comment(number, text)`, `close(number, reason)`. JSON through `requests`; never shells out.

### 2.14 pipeline.py and the command line

`python -m traderscore score [--max-refresh N]`
1. Load caches; pass every fundamentals record through `sanitise`. Scrape and merge the universe.
2. FX. If no usable rates at all: write status with `ok: false`, exit 0.
3. Prices for every ticker not pre-excluded or known (from cache) to be excluded.
4. Refresh fundamentals until the queue, cap, 70-minute budget or rate limit ends it. Save the cache every 100 tickers.
5. Metrics, screen, score, rolling. Each company's metrics are computed inside a `try`: an unexpected exception is logged, the company is unscored `data_error`, and the loop continues.
   **Provisional runs.** A run is provisional if any of these holds; a provisional run is published but is never used for movement (section 4), and its history file says `provisional: true`:
   - fundamentals coverage is under 80% (section 3);
   - **an index is `missing`** (its page could not be used and there is no saved list), so part of the universe is absent;
   - **a currency with no rate is needed by many companies.** After the refresh, count for each currency without a rate the companies that depend on it, through their quote currency or their financial-statement currency (companies never scored, that is financials and non-equities, do not count). If any currency accounts for at least 20 companies or at least 2% of the universe, the run is provisional. Smaller gaps stay as per-company `no_fx`.

   For the last two, `status.message` says so in plain words, naming each missing index and each currency with the number of companies affected, and ends "These results are provisional." `ok` stays `true` because results were published. Low coverage alone leaves `message` null (the page already explains it from the coverage figure).
6. **Publish guard**: publish `latest.json`, `scores.json` and the history file only if price coverage >= 70% and at least 30 companies are scored. Otherwise leave the previous files untouched, and set `ok: false` with a plain message (to which any missing-index or missing-rate sentence is added).
7. Always write `status.json` and caches.

`python -m traderscore portfolio --out results.json`: sweep issues, then value positions, save, write results for replying. `--only-sweep` skips revaluing existing positions (used by the track workflow).
`python -m traderscore reply --in results.json`: comment and close, after the push has succeeded. Each failure is logged; if any reply failed the command prints one `::warning` line, which GitHub shows on the run page, and still exits 0.

A failure to **list** the issues (API error, Issues turned off) is caught: it is logged, recorded in `portfolio.json` as `issues_status.ok: false` with a message, and the valuation of existing positions goes ahead as normal.

Partial data is success (exit 0). Only programming errors, corrupt portfolio files or failed saves exit non-zero.

## 3. JSON schemas

All files have `"schema": 1`. Dates are `YYYY-MM-DD`; timestamps are UTC ending in `Z`. Unknown is `null`. Examples are illustrative.

### docs/data/latest.json
```json
{"schema": 1, "model_version": "1.0", "run_date": "2026-12-31",
 "generated_at": "2026-12-31T06:31:10Z", "provisional": false,
 "scored": 612, "previous_run": "2026-12-30",
 "top": [{
   "rank": 1, "ticker": "NXT.L", "name": "NEXT plc", "region": "UK",
   "country": "United Kingdom", "sector": "Consumer Cyclical", "industry": "Apparel Retail",
   "score": 76.3, "pillars": {"quality": 88.2, "value": 71.5, "momentum": 64.0},
   "metrics": {"roe": 0.41, "roa": 0.142, "op_margin": 0.178, "cash_conv": 1.08,
     "fcf_yield": 0.061, "earn_yield": 0.055, "ebitda_ev": 0.083,
     "net_debt_ebitda": 0.9, "mom_12_1": 0.184, "mom_6": 0.071},
   "peer_group": "sector", "mcap_gbp": 14500000000,
   "price": 12345.0, "currency": "GBp", "price_date": "2026-12-30",
   "fundamentals_date": "2026-12-27", "flags": [],
   "move": {"status": "up", "delta": 2, "previous_rank": 3,
     "days_in_top10": 6, "first_seen": "2026-12-23"}}],
 "left": [{"ticker": "ABC", "name": "Example Corp", "previous_rank": 9, "rank": 14}]}
```
`peer_group` is `sector` if at least half of the metrics used sector percentiles, else `all`. `left[].rank` is `null` if now unscored. `region` is one of `UK`, `US`, `Europe`, `Asia-Pacific`.

### docs/data/scores.json (all scored, rank order, arrays to stay small)
```json
{"schema": 1, "run_date": "2026-12-31",
 "columns": ["rank","ticker","name","region","sector","score","quality","value","momentum"],
 "rows": [[1,"NXT.L","NEXT plc","UK","Consumer Cyclical",76.3,88.2,71.5,64.0]]}
```

### docs/data/history/YYYY-MM-DD.json (top 50)
```json
{"schema": 1, "date": "2026-12-31", "model_version": "1.0", "provisional": false,
 "scored": 612, "top": [["NXT.L", 76.3], ["ABC", 75.9]]}
```
Rank is position + 1.

### docs/data/status.json
```json
{"schema": 1, "attempted_at": "2026-12-31T06:31:10Z", "ok": true, "message": null,
 "last_published": "2026-12-31",
 "universe": {"total": 1705, "excluded": 450, "with_fundamentals": 1190, "with_prices": 1231,
   "scored": 612, "coverage": 0.948},
 "fundamentals": {"refreshed": 260, "failed": 9, "oldest_used": "2026-12-19",
   "median_age_days": 3, "rate_limited": false},
 "indices": {"sp500": {"source": "live", "date": "2026-12-31", "count": 503},
   "nikkei225": {"source": "cached", "date": "2026-12-30", "count": 225}},
 "unscored": {"small_cap": 41, "negative_fcf": 120, "high_debt": 210},
 "fx_date": "2026-12-30"}
```
`excluded` includes wiki and Yahoo exclusions. `coverage = with_fundamentals / (total - excluded)`, where `with_fundamentals` counts non-excluded companies with a record no older than 45 days. `provisional = coverage < 0.80, or an index is missing, or a widely needed currency has no rate` (section 2.14, step 5).

`message` is null on a complete run. With `ok: true` it is non-null only for a provisional run caused by a missing index or exchange rate, for example `"No exchange rate for USD was available, so 487 companies that need it could not be scored. These results are provisional."`. With `ok: false` it says why nothing was published. `unscored` may hold any reason from section 2.9, including `one_off_income`, `price_glitch` and `data_error`.

### docs/data/portfolio.json
```json
{"schema": 1, "updated_at": "2026-12-31T06:33:00Z", "stake_gbp": 500.0,
 "summary": {"open_count": 1, "closed_count": 1, "contributed": 1000.0,
   "open_value": 510.33, "closed_proceeds": 542.67, "total_value": 1053.0,
   "pnl": 53.0, "pnl_pct": 0.053, "realised": 42.67, "unrealised": 10.33},
 "open": [{
   "id": "NXT.L-12", "ticker": "NXT.L", "name": "NEXT plc", "currency": "GBp",
   "opened_at": "2026-12-29T14:02:00Z", "open_issue": 12,
   "entry_price": 12345.0, "entry_price_date": "2026-12-28", "entry_fx": 1.0,
   "units": 4.05022276, "cost_gbp": 500.0,
   "price": 12600.0, "price_date": "2026-12-30", "fx": 1.0, "value_gbp": 510.33,
   "pnl_gbp": 10.33, "pnl_pct": 0.0207, "price_effect_gbp": 10.33, "fx_effect_gbp": 0.0,
   "price_state": "ok", "stale_runs": 0, "suspect_runs": 0,
   "splits_through": "2026-12-30", "splits": [],
   "in_universe": true, "rank": 1, "score": 76.3}],
 "closed": [{
   "id": "ABC-10", "ticker": "ABC", "name": "Example Corp", "currency": "USD",
   "opened_at": "2026-11-02T10:00:00Z", "open_issue": 10,
   "entry_price": 200.0, "entry_price_date": "2026-10-30", "entry_fx": 0.75,
   "units": 3.33333333, "cost_gbp": 500.0,
   "closed_at": "2026-12-15T09:10:00Z", "close_issue": 11,
   "exit_price": 220.0, "exit_price_date": "2026-12-14", "exit_fx": 0.74,
   "proceeds_gbp": 542.67, "pnl_gbp": 42.67, "pnl_pct": 0.0853,
   "price_effect_gbp": 50.0, "fx_effect_gbp": -7.33, "splits": []}],
 "handled_issues": [10, 11, 12, 13],
 "rejected_issues": {"13": {"outcome": "duplicate", "ticker": "NXT.L"}},
 "issues_status": {"ok": true, "message": null, "unanswered": []}}
```
`fx` is pounds per one **major** unit. `price_state` is `ok`, `stale` or `suspect`.

Every figure in this example adds up as displayed: 510.33 + 542.67 = 1053.00; 1053.00 − 1000.00 = 53.00 = 42.67 + 10.33; 50.00 + (−7.33) = 42.67. That is the rule in section 5 ("Value" and "Totals"), not a coincidence. (Sums of the unrounded values would give 1052.99, which is why version 1's "unrounded sums" rule contradicted this example.)

`handled_issues` holds every issue number about which a decision was made (last 500). `rejected_issues` holds the result of the newest 50 requests that changed nothing, so the same reply can be sent again. `issues_status` reports the last read of the tracking issues: `ok` false with a `message` when the list could not be read, and `unanswered` listing handled issues that were found still open (their reply was sent again). A file written by version 1 lacks the last two keys; they are filled in on load.

### docs/data/portfolio_history.json
```json
{"schema": 1, "columns": ["date","total_value","contributed","open_count"],
 "rows": [["2026-12-30", 1047.21, 1000.0, 1], ["2026-12-31", 1053.0, 1000.0, 1]]}
```

### Repo growth
Overwritten: everything except the daily history file (about 1.5 KB) and one history row (about 40 bytes). About 260 run days a year gives under 1 MB of visible growth. Git history also keeps compressed changes to the caches; expect some tens of MB a year, well below GitHub's recommended 1 GB. Never commit raw price series.

## 4. Rolling top 10

`movement(ranked, history, run_date)`. `history` holds the last 60 snapshots dated **before** `run_date`, so re-running on the same day gives the same answer and overwrites that day's file.

- Use only snapshots with `provisional: false` and the same `model_version`. A partial universe or changed formula would produce false movement.
- Previous = the newest usable snapshot. None, or today's run is provisional (for any of the three reasons in section 2.14, step 5): `status: "first"`, `delta: null`, `days_in_top10: null`, and `left: []`. So a day on which, say, every US company was missing for want of a USD rate creates no false "new" and "left" entries, neither that day nor the day after.
- Previously in the top 10: `up`, `down` or `same`; `delta = previous_rank - rank` (positive means up).
- Not previously in the top 10: `new`; `previous_rank` is given if it was 11-50.
- `days_in_top10`: consecutive usable **run days** in the top 10, counting today. A missing run neither adds nor breaks the streak. Capped at 61; the UI shows "60+".
- `first_seen`: first date of the current streak.
- `left`: in the previous top 10, not in today's.

"Days" means days on which the model ran.

## 5. Paper-portfolio accounting

Definitions: `p` = price ÷ unit divisor (pounds, not pence); `fx` = pounds per major unit.

**Open.** Allowed if the ticker is in the current universe (including companies the model does not score, such as banks). Price is the last **completed** close from `fetch_quote`, never a live partial bar; it must be at most 10 days old. `units = 500 / (p × fx)`, fractional, 8 decimals. Cost is exactly £500. Set `splits_through` to the newest raw bar date returned, including an incomplete bar.

**Entry-price check.** Before opening, compare the entry close with the completed close before it in the same download (Yahoo has already restated both for splits). If it is more than 3 times, or less than one third of, that close, do **not** open the position: reply that the latest price looks wrong and to try again after the next daily run, close the issue as not planned, and record the issue as handled (outcome `price_suspect`). This is the same 3x rule that guards valuations and closes. Exactly 3x is allowed. If the download holds no earlier completed close there is nothing to compare and the price is accepted.

**Value.** `value = units × p × fx`, rounded to 2 decimals for `value_gbp`. Displayed figures must add up to the penny, so each is derived from the rounded ones:
- `pnl_gbp = value_gbp − cost_gbp`;
- `price_effect_gbp = round(500 × (p / p_entry − 1), 2)`;
- `fx_effect_gbp = pnl_gbp − price_effect_gbp` (it includes the small cross term, and absorbs at most half a penny of rounding);
- `pnl_pct = pnl_gbp / cost_gbp`, 4 decimals.

The same holds for a closed position, with `proceeds_gbp` in place of `value_gbp`.

**Splits.** Yahoo's `Close` is already restated for splits, so stored units would be wrong. For each split dated after `splits_through` in the raw frame: `units ×= ratio`, `entry_price ÷= ratio`, append it to `splits`; then set `splits_through` to the newest raw bar date. Value is unchanged by the split itself. Do this before valuation and before closing.

**Quote window.** The quote for an existing position, for valuation and for closing alike, starts at `min(splits_through, today − 30 days) − 5 days` (`splits_through`, or the entry date if it is unreadable), however long ago that is. A fixed 30-day window would miss a split that happened during a longer gap in valuation: last mark 3 August, 2:1 split 7 September, untrack 31 December would pay out £250 instead of £500. Within one run a quote is cached per ticker together with its window start, and is reused only for a request whose window is no longer; a shorter cached window is fetched again.

**Problems on the day.**
- No price, no FX, or no bar newer than 10 days: keep the last value, `price_state: "stale"`, `stale_runs += 1`. The position stays in the totals. After 10 stale runs the UI says it may be suspended or delisted. Never close automatically. A market holiday is not stale: an unchanged but recent bar is `ok`.
- After splits, a price ratio against the last mark above 3 or below 1/3: keep the old mark, `price_state: "suspect"`, `suspect_runs += 1`; accept the new price on the third consecutive suspect run.
- Dropped from the universe: keep tracking by ticker; `in_universe: false`, `rank` and `score` null.

**Close.** `untrack X` works for any open position, in the universe or not. Exit at the last completed close; if unavailable, use the last stored mark and say so in the reply. Proceeds are held as simulated cash and never reinvested.

**Duplicates.** `track X` while X is open: no change, explain and close the issue. After closing, tracking again creates a new £500 position, but only from a **new** issue: the refused one is recorded as handled and can never open anything. `untrack X` when not open: explain and close the issue; likewise it can never close a position opened later.

**Totals.** Sums of the rounded position figures, so the summary is exactly the sum of what the rows show: `open_value` = Σ `value_gbp`; `closed_proceeds` = Σ `proceeds_gbp`; `total_value` = `open_value + closed_proceeds`; `contributed` = 500 × positions ever opened; `unrealised = open_value −` cost of open positions; `realised = closed_proceeds −` cost of closed positions; `pnl = realised + unrealised = total_value − contributed` = Σ of every position's `pnl_gbp`. `pnl_pct = pnl / contributed`, null if nothing contributed. This keeps the chart continuous when a position closes.

**History.** Upsert one row per UTC date: after each daily valuation, and after a Track/Untrack.

**Ignored, and stated in the Portfolio view:** dividends, dealing costs, bid-offer spread, stamp duty, tax.

## 6. GitHub Actions

Use `actions/checkout@v7` and `actions/setup-python@v7` (current majors when this was written; pin to full commit SHAs with the version in a comment). Every workflow starts with `permissions: {}` and grants rights per job. Python 3.12, `cache: pip`.

### scripts/commit_push.sh MESSAGE PATH...
`set -euo pipefail`. Set the bot identity (`github-actions[bot]`). `git add -- PATHS` for those that exist; exit 0 if nothing is staged. Commit. Up to 5 attempts: `git pull --rebase origin main`, `git push origin HEAD:main`; wait 3, 6, 12, 24 s between attempts. On a rebase conflict: `git rebase --abort`, exit 1. Never force-push.

### daily.yml
```yaml
on:
  schedule: [{cron: "40 5 * * 2-6"}]
  workflow_dispatch:
    inputs:
      max_refresh: {description: "Maximum companies to refresh (blank = automatic)", required: false, default: ""}
```
Job `score`: timeout 150 minutes; `permissions: contents: write` only (it commits data and never calls the Pages API; the Pages build is requested by the `portfolio` job, which is the only job with `pages: write`); concurrency `group: traderscore-score`, `cancel-in-progress: false`.
1. Checkout `ref: main`; set up Python; `pip install -r requirements.txt`.
2. Run `score`. Pass `max_refresh` through an environment variable; Python accepts only an integer from 0 to 2000, blank meaning automatic.
3. Commit (`if: ${{ !cancelled() }}`) `data docs/data/latest.json docs/data/scores.json docs/data/status.json docs/data/history`, so partial cache progress survives a crash.

Job `portfolio`: `needs: score`, `if: ${{ !cancelled() }}` (value positions even if scoring failed); timeout 20; `permissions: contents: write, issues: write, pages: write`; concurrency **`group: traderscore-portfolio`, `queue: max`, `cancel-in-progress: false`**.
1. Fresh checkout of `main`, so it sees the new scores; Python; install.
2. `portfolio --out results.json` with `GH_TOKEN: ${{ github.token }}`.
3. Commit `docs/data/portfolio.json docs/data/portfolio_history.json`.
4. `reply --in results.json`, only after a successful commit step.
5. Request a Pages build: `gh api -X POST "repos/$GITHUB_REPOSITORY/pages/builds"`, `continue-on-error: true`.

### track.yml
```yaml
on: {issues: {types: [opened]}}
```
Job condition:
```yaml
if: >-
  github.event.issue.user.login == github.repository_owner &&
  (startsWith(github.event.issue.title, 'track ') || startsWith(github.event.issue.title, 'untrack '))
```
Timeout 15; `permissions: contents: write, issues: write`; the **same** job-level concurrency block as the `portfolio` job. `queue: max` matters: the default keeps only one waiting run and cancels the others, so tapping Track on three companies quickly could lose one.
Steps: as `portfolio` above, with `--only-sweep`, and without the Pages build.

Sweep: list open issues created by the owner, oldest first; ignore pull requests; check the author again in Python (case-insensitive, against `GITHUB_REPOSITORY_OWNER`). Then, for each issue:

1. If its number is in `handled_issues`, a decision was made at an earlier run and the reply or the close did not arrive. Send that reply again and close it. Take **no** action, whatever the title says now (the owner may have edited it).
2. Otherwise parse the title with the strict grammar (section 2.11). **If it is not exactly a command, leave the issue completely alone: no comment, no close, no record.** The owner can file ordinary issues such as "Track page is slow" in the same repository. (The workflow's `startsWith` condition is only a cheap filter for when to start a run; Python decides.)
3. Otherwise decide, record the number in `handled_issues` at once, and queue the reply.

| Outcome | Reply and state | Recorded as handled |
|---|---|---|
| opened / closed position | details; close as completed | yes |
| duplicate, unknown ticker, not open | reason; close as not planned | yes |
| latest price looks wrong (`price_suspect`, section 5) | say so, and to try again after the next daily run; close as not planned | yes |
| price or FX temporarily unavailable | leave open for the next daily run; comment only if the issue has no comments yet | **no**: nothing was decided |

Replies happen after the push. **An issue can act at most once.** `handled_issues` (last 500 numbers) is written for every decision, whatever the outcome and whether or not the reply later succeeds, so the next sweep can only repeat the reply and the close, never the action. Without this, a "duplicate" reply that failed would leave `track X` open, and after a later `untrack X` the old issue would open a new position; in the same way an old "not open" `untrack X` could close a position opened afterwards. The wording of a refused request is kept in `rejected_issues` (newest 50) so the same reply can be sent; opened and closed positions are found by their issue number. Issue numbers are never reused.

If the list of issues cannot be read, the run logs it, sets `issues_status` in `portfolio.json`, and carries on with the valuation (section 2.14).

### Security rules
- Never put `${{ github.event.issue.* }}` in a `run:` block. The title is needed only in the job `if:` (an expression, not a shell) and is otherwise read by Python through the API. If a step ever needs it, pass it by `env:`.
- Never use the issue body. Never check out code from anything but `main`. No `pull_request_target`, no extra secrets.
- Issues from anyone else are ignored without a reply, so strangers cannot make the bot post.

### tests.yml
On `push` (paths-ignore `data/**`, `docs/data/**`) and `pull_request`; `permissions: contents: read`; run `pytest -q` and `node --test tests/js/`.

## 7. Front end

> **Note, 31 December 2026: visual direction replaced.** The owner rejected the dark "night
> chart" look and the score beam described below and chose **"League table"**: white ground
> (#FFFFFF), black text and rules (#111111), square edges, no cards, shadows or gradients,
> light theme only; a black header band; a grey POS | COMPANY | PTS | TRACK strip; one 58 px
> row per company with a movement marker (▲n, ▼n, N, –) and the pillar scores as
> "Q 94 V 78 T 88"; a 44 px square Track button ("+", or solid black "£" when tracked); a
> three-tab bottom bar TABLE | MY £500s | ALL; Barlow Condensed 600/700 for headings,
> numbers and tabs (uppercase allowed) and Barlow 400/500/600 for text. The whole top 10
> fits one 390 x 844 screen, so the table shows whole-number scores and the detail panel
> shows one decimal. "All scored companies" is its own tab. Everything else in this
> section still applies: views, states, data loading, Track and Untrack, accessibility,
> the content policy and the disclaimer. Where the tokens, type, beam and wireframe below
> disagree with this note, this note wins.

Vanilla ES modules; no build, CDN, analytics or cookies. A CSP meta tag: `default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; manifest-src 'self'; connect-src 'self' https://raw.githubusercontent.com`. Consequently no inline styles in HTML; set bar widths through SVG attributes. All external text goes in with `textContent`, never `innerHTML`.

### Visual direction: "night chart"
A nautical chart seen in night mode: deep blue-green water, pale ink, thin rules, and colour used only where it encodes something. It is a dense ranked list, not a stack of identical floating cards.

| Token | Value | Use |
|---|---|---|
| `--deep` | #10242E | page |
| `--shelf` | #18323E | expanded row, summary band, bottom bar |
| `--rule` | #2F5160 | hairlines, empty track of bars |
| `--ink` | #EAF0F2 | text (13.9:1 on deep) |
| `--ink-2` | #9FB4BD | secondary text (7.4:1) |
| `--quality` | #6FB7E9 | quality |
| `--value` | #F2C14E | value |
| `--momentum` | #E58FB1 | momentum |
| `--gain` / `--loss` | #7ED0B3 / #FF9B85 | profit / loss, always with a + or − sign as well |

Type: Barlow 400 and 500 for text; Barlow Semi Condensed 600 for scores, ranks and money. Take latin woff2 files from the npm `@fontsource` packages (OFL), `font-display: swap`, fallback `system-ui`. Sizes 13, 15 (body), 18, 24, 40 px. Numbers right-aligned with `font-variant-numeric: tabular-nums`. Sentence case everywhere: no all-caps labels, emoji, gradients or shadows.

Spacing on a 4 px grid; 16 px side margins; max width 560 px, centred on larger screens, contents left-aligned. Radius 4 px on buttons only. Touch targets at least 48 px. Visible focus ring in `--ink`. Respect `prefers-reduced-motion`; the only motion is a 150 ms row expansion. No horizontal scrolling at 320 px.

**The signature element is the score beam**: one bar, 100 units wide, divided into tracks of 40, 35 and 25 for Quality, Value and Momentum, with 2-unit gaps in addition. Each track is filled by its pillar score, so the filled length adds up to the score. It shows both what the score is and why. Spend the visual effort here and keep all else quiet.

```
┌──────────────────────────────────┐
│ TraderScore                      │
│ Screen result for 31 Dec 2026    │
│ 612 companies scored             │
├──────────────────────────────────┤
│  1  NEXT plc                76.3 │
│     NXT.L, UK, retail            │
│     ███████████░ ██████░░ ████░░ │
│     Up 2, day 6 in the top 10    │
│                          [Track] │
├──────────────────────────────────┤
│  2  ...                          │
├──────────────────────────────────┤
│    Top 10     │    Portfolio     │  fixed, thumb reach
└──────────────────────────────────┘
```

### Top 10 view (`#top`, default)
Header: run date, scored count and a "Data coverage" disclosure showing: companies in the universe, excluded as financial or property, with current fundamentals, scored, median age of fundamentals, indices using a saved list, and the main reasons for not scoring in plain words.

Beneath it, one legend line for the three pillar colours and weights.

Each row: rank, name (max 2 lines), score, "ticker, region, industry", beam, movement, Track button. Movement text: "New today", "Up 2", "Down 1", "No change", plus "day 6 in the top 10"; nothing for `first`. Do not rely on colour or arrows alone.

Tap the row's name area (a real `<button aria-expanded>`) to open details: three pillar scores with weights; the metrics as labelled values in groups ("Free cash flow yield 6.1%"); net debt / EBITDA ("Net cash" if negative); market cap in GBP; last close with date; fundamentals date; whether compared with its sector or all companies; flags in plain words (`one_off_cash` -> "Cash flow looks distorted by a one-off, so cash measures were left out"); link "Look up on Yahoo Finance". Only one row open at a time. The flags a scored company can carry are `one_off_cash` and `missing:<component>`. `one_off_income` and `price_glitch` are not flags: such companies are unscored, and the two appear among the reasons in "Data coverage" ("profit above EBITDA, which points to a one-off gain", "a one-day price move of more than threefold"), as does `data_error` ("figures could not be processed").

After the list: "Left the top 10" when not empty. Then **"All scored companies"**: a button that loads `scores.json` on demand, with a search box for name or ticker; show 25 results at a time, each with rank, score and Track. This lets any scored company be tracked, not just ten.

### Track and Untrack
Derive the repo in `logic.js`: `owner = hostname.split(".")[0]` when the host ends `.github.io`, `repo = pathname.split("/")[1]`. Otherwise (local preview) use the constants `dstark0011` / `TraderScore`.

The control is an `<a target="_blank" rel="noopener">` styled as a button, to
`https://github.com/{owner}/{repo}/issues/new?title={encodeURIComponent("track NXT.L")}&body={...}`
Body: "Submit this issue to open a simulated £500 position. No real money is involved."

On first use, explain above the list: "Track opens GitHub. Press Create there and the £500 paper position appears here in a few minutes." Store dismissal in `localStorage`.

After tapping, save `{ticker, action, at}` in `localStorage`. For 30 minutes, unless the portfolio already reflects it, show "Waiting for GitHub" beneath the still-usable button. If already open, show "Tracking" and link to the portfolio. Untrack is in the expanded portfolio row and labelled "Stop tracking". Wrap `localStorage` in try/catch.

Refetch when the page becomes visible again if the data is over 60 s old, and offer a "Refresh" button. Raw GitHub content can be cached for about 5 minutes, so say "a few minutes", not "now".

### Portfolio view (`#portfolio`)
1. Summary band: total paper value (40 px); profit or loss in £ and %; "£1,000.00 put in"; open and closed profit.
2. Inline SVG line chart from `portfolio_history.json`: total value as a 2 px `--ink` line, amount put in as a 1 px dashed `--ink-2` step line, both directly labelled at the right end. Two or three y labels in pounds, first and last dates on x. The y range covers both lines with 5% padding and need not start at zero. Minimum range £10. One data point draws a dot and "The chart starts building tomorrow". Tap or drag shows date and value. Give it `role="img"` and a text summary. Range buttons: 1 month, 3 months, All.
3. Open positions, newest first: name, ticker, value, profit in £ and %. Expanded: entry price and date, latest price and date, units, "Share price +£50.00, currency −£7.33", current rank/score, Stop tracking. Show stale/suspect states in words.
4. Closed positions, in a fold that is collapsed by default: each row shows name, ticker and closing date, proceeds, profit in £ and %. A row expands exactly like an open position to show the dates it was tracked, entry price and date, exit price and date, units, amount put in, proceeds, profit, and the share-price and currency effects. Nothing is cut off with no way to read it.

The two money columns size to their content. The heading and all rows of a list share one CSS grid (`subgrid`), so the columns are as wide as the widest figure and stay aligned; the percentage sits under the pound figure; the name takes the remaining width and shortens with an ellipsis (the full name is in the expanded row). Required to hold at least "+£99,999.99" and "+999.90%" at 320 px and 390 px with no overflow or truncation of a figure. Browsers without `subgrid` get fixed columns wide enough for the same figures in smaller type.

**Folds keep their state.** "Data coverage" and "Closed positions" stay open or closed as the reader left them when the view is built again (tapping a row, changing the chart period, a refresh, changing tab and coming back). The state is held in the page's state object, not in the DOM.
5. Note: "Paper values only. Dividends, dealing costs, spreads and tax are not included. Currency changes are."

Display `GBp` prices as `12,345p`; other currencies through `Intl.NumberFormat` with a try/catch fallback to "123.45 XYZ". Use a true minus sign (−). Dates like "31 Dec 2026".

### States
| State | Text |
|---|---|
| No `latest.json` or `status.json` | "No results yet. In the repository, open Actions, choose Daily scores, and press Run workflow. The first run can take about an hour." with a link to Actions |
| `provisional` | "Early results: 46% of companies have data so far. Ranks will shift until this passes 80%." |
| `status.ok` false | "Today's update did not finish. Showing results from 30 Dec 2026." |
| Results over 4 days old | "These results are 6 days old. Check the Actions page." |
| Empty portfolio | "Nothing tracked yet. Use Track on any company to start a simulated £500 position." |
| Network failure | "Could not load the data. Check your connection and refresh." Keep the last rendered data. |
| Provisional because an index or exchange rate is missing | the text of `status.message`, when `status.ok` is true and `status.last_published` is the run on screen. The "Early results" line is shown as well only if coverage is under 80%. |
| `portfolio.issues_status.ok` false (Portfolio view) | "Track and Stop tracking requests could not be read from GitHub at the last run. They stay open there and will be tried again." |

Load each file independently: a missing portfolio must not break the Top 10. Loader: raw URL with `cache: "no-store"`, 8 s timeout, then relative `data/...`; on localhost, relative only. When raw succeeds, use it.

Each source answers ok, missing (HTTP 404) or error (anything else, including a timeout or bad JSON). The first ok wins. **A file is treated as absent only if every source answered 404.** If any source errored and none succeeded, the result is an error: the data held for that file is kept exactly as it was and the network notice is shown. (Otherwise a failed read of raw.githubusercontent.com followed by a 404 from a Pages copy that has not been built yet would wipe the portfolio to "Nothing tracked yet" with no warning.) The decision is `mergeLoads` and `applyLoad` in `logic.js`.

**Routing.** `#top`, `#portfolio` and `#all` are the only hashes that select a view. Any other hash keeps the view that is showing (`viewFromHash` in `logic.js`). The skip link reads "Skip to the main content", which is true on every tab; it moves focus to `<main>` for the current view and does not change the hash.

Disclaimer, visible on both views above the bottom bar: "TraderScore is a personal research tool. Scores are the output of a simple model using data that may be wrong or late. This is not financial advice." Include `<noscript>` text.

## 8. Test plan

No test may use the network. Block sockets in `conftest.py`. Clients are replaced with fakes. Use fixed `now` values. Fixtures are 3-6 rows, include a decoy table, and mimic real quirks.

| File | Must cover |
|---|---|
| `test_tickers.py` | `BRK.B`->`BRK-B`; `BT.A`->`BT-A.L`; `AV.`->`AV.L`; `NOVO B`->`NOVO-B.CO`; `SEHK: 5`->`0005.HK`; `SEHK: 9988`; `SGX: D05`; `543A`->`543A.T`; Euronext for all six countries; "Euronext Athens" is `.AT`; unknown exchange -> None; footnotes and non-breaking spaces; regex rejects `A;ls`, `$(x)`, newline, 30 characters |
| `test_parsers.py` | each of the 8 parsers: right table chosen past a decoy; reordered columns; Nikkei list with alphanumeric code and nested list; empty page -> empty list |
| `test_universe.py` | accepted; count out of range -> cached; exception -> cached; no cache -> missing; FTSE/STOXX overlap de-duplicated with UK region; pre-exclusion keeps "Industrial Goods and Services" |
| `test_markets.py` | at 05:40 UTC a Tokyo bar for today is dropped and the previous kept; New York previous close kept; winter and summer time; `GBp` versus `GBP`; `on_or_before` gap limit |
| `test_fx.py` | GBPJPY inverted; pence price ÷100 but market cap not ÷100; unknown currency; stale cache at 7 and 8 days; 25% jump rejected |
| `test_fundamentals.py` | NaN, "Infinity" and None; missing `financialCurrency`; empty info keeps old data; queue order, cap, 7/60-day rules, failure waits; queue is deterministic |
| `test_metrics.py` | HKD price with CNY statements; GBp price with USD statements; market cap rolled forward; a 2:1 split since fetch does not change market cap; EV <= 0; NI <= 0; both one-off rules; each bound just inside and outside; momentum on month ends; glitch; short history; stale price; **market cap of 0, negative, NaN, infinite, text -> `no_market_cap`; every field fed zero, negatives, None, NaN, infinities, strings, booleans, lists and dicts without an exception or a non-finite result; bad bars ignored; zero rate -> `no_fx`** |
| `test_scoring.py` | every exclusion reason and precedence; exactly 3.0 debt fails; net cash passes; exactly £1bn passes; percentile extremes 0 and 100, ties, n=1; group of 19 falls back and 20 does not; missing component = 50; two missing -> insufficient; Q 88.2, V 71.5, M 64.0 -> 76.3; duplicate listings; tie-breaks; result independent of input order; **`one_off_income` and `price_glitch` reported by name and after the hard filters; a company whose screen raises is `data_error` and the rest are ranked** |
| `test_rolling.py` | first run; new, up, down, same; previous rank 11-50; streak across a missing day; same-day re-run is identical; provisional and older-model snapshots ignored; left list |
| `test_portfolio.py` | pence: 12,345p -> 4.05022276 units; USD example in section 3 gives 542.67, +50.00, −7.33; duplicate; track again after close; stale; market holiday not stale; suspect accepted on third run; 2:1 split and split on an incomplete bar; dropped ticker still valued; close without price; totals; history upsert; corrupt file raises; **over random portfolios every displayed figure adds up to the penny; the section 3 example reproduces; entry-price check at, inside and outside 3x, with a partial bar and with nothing to compare; a version 1 file is accepted** |
| `test_commands.py` | case and spacing; `untrack`; injection strings; emoji; extra words; missing ticker; **ordinary issue titles that mention tracking are not commands**; reply never contains raw title or a live `@mention` |
| `test_pipeline.py` | complete run with fakes and valid schemas; rate limit part-way still publishes; low price coverage leaves old files byte-identical; push-then-reply retry does not open twice; non-owner ignored; pull request ignored; **owner issues that are not commands get no reply and are not closed**; temporary price failure stays open; several issues in one sweep; no NaN in any output. Its universe is one index, so that the missing-index rule does not make every run provisional |
| `test_pipeline_guards.py` | **bad market caps, a damaged committed cache and an exception for one company do not stop the run; a missing rate for many companies -> provisional, named in the message, no false movement that day or the next; a small gap stays `no_fx`; the 20-company and 2% thresholds; a missing index with no saved list -> provisional and named; a split during a long gap is applied at valuation and at untrack with one fetch; a short-window quote is never reused for a longer window; an unanswered duplicate, not-open or unknown-ticker request can never act later, nor can a handled issue whose title was edited; a suspect entry price is refused; valuation runs when issues cannot be listed and the failure is reported; failed replies are counted and warned about** |
| `test_net.py` | fake session/yfinance: back-off order 60/180/420, batching, missing tickers retried, info pause |
| `test_policy.py` | pure modules import no network code or `datetime.now`; workflows contain no `github.event.issue` in a `run:`; user-visible files and reply templates contain none of the prohibited words; **each job holds a permission only if one of its steps uses it; the data folders hold only the file names in section 1 (true before and after real runs); the hand-written source under `docs/` and `traderscore/` embeds no sample market data** |
| `js/logic.test.mjs` | owner/repo from Pages URL and fallback; issue URL encoding; beam lengths sum to the score; money, pence, minus and null formatting; chart with 0, 1 and many points and a flat line; pending expiry; **a file is absent only if every source said 404; a failed load keeps the held data; only a view name in the hash changes the view (so `#main` does not); fold state per fold; the provisional message; the portfolio notice** |

Manual checks by the tester: serve `docs/` locally with example JSON and take screenshots at 360×800 and 1280×800 for each state in section 7; 320 px has no sideways scrolling; a company called `<img src=x onerror=alert(1)>` appears as text; keyboard use; no console or CSP errors. Run `actionlint` if available (an older version may not know `queue: max`; that warning alone is acceptable).

## 9. One-time setup

1. Repo must be **public** (free Pages). The code, scores and paper portfolio will be visible to anyone.
2. Settings > Actions > General > Workflow permissions > **Read and write permissions**, Save.
3. Settings > Pages > Source "Deploy from a branch" > branch **main**, folder **/docs**, Save.
4. Settings > General > Features: check **Issues** is on.
5. Actions > **Daily scores** > Run workflow, leaving the box blank. Roughly 45-90 minutes. It should cover most companies.
6. If the page says "Early results", run it again once the first has finished. Usually two or three runs are enough.
7. Open `https://dstark0011.github.io/TraderScore/` in Chrome on the phone, then menu > Add to Home screen.
8. Sign in to github.com in that browser. If links open the GitHub app and the title is blank, type it by hand (`track NXT.L`), or stop the app opening GitHub links in Android's app settings.
9. Test one Track. It should be answered and closed within a few minutes.

After this it runs at about 05:40 UTC, Tuesday to Saturday.

## 10. Known limitations

- Yahoo data is unofficial and free. It may be wrong, late or blocked, especially from GitHub's shared machines. The app shows gaps but cannot fix them.
- The checks catch impossible values, not plausible wrong ones. The top of any ranking attracts data errors, so check a company's accounts before relying on its place.
- The formula and weights are judgement, not fitted or back-tested. There is no evidence here that a high score leads to a higher return.
- It uses today's index members, and trailing results only. It knows nothing of forecasts, news, management or accounting problems.
- Banks, insurers, other financials (including payment firms and exchanges) and property are left out. Companies whose debt figure Yahoo omits are left out too, as are companies whose profit is above EBITDA (a likely one-off gain) and companies with a one-day price move of more than threefold in the last 13 months, even if that move was real.
- On a day when an index list or a widely used exchange rate is unavailable, the table is published as provisional with those companies missing, and that day is left out of the movement arrows.
- "Asia-Pacific" means Japan, Hong Kong, Singapore and Australia. South Korea, Taiwan, India and most of mainland China are not covered; neither are Canada and Latin America.
- Return on capital is approximated by return on equity and assets. Enterprise value ignores minority interests, preference shares and pensions. Debt normally includes leases.
- Percentiles are relative: a good score in a weak sector means better than its peers, not good outright.
- Fundamentals can be about a week old, or up to 45 days if refreshes fail.
- Paper positions use the last completed close, a price that could not have been dealt at afterwards, and omit dividends and all costs. Real results would differ.
- GitHub may start scheduled runs late or occasionally skip one. GitHub can also turn schedules off in public repos that have been inactive for about 60 days; the daily commits should prevent that.
- Wikipedia lists can be out of date or change layout; the app then uses its last good list.

## 11. Changes in version 1.1

Made after an independent test of the first build. Each is specified in the section named.

| Change | Section |
|---|---|
| A market cap of zero or less is `no_market_cap`; no input can raise in the scoring path; cached records are type-checked; an exception for one company is `data_error`, not the end of the run | 0, 2.7, 2.8, 2.9, 2.14 |
| `one_off_income` and `price_glitch` are explicit unscored reasons, no longer flags that led to `insufficient_data` | 2.8, 2.9, 7 |
| A missing index with no saved list, or a missing exchange rate needed by 20 companies or 2% of the universe, makes the run provisional with a message | 2.14, 3, 4, 7 |
| The data-folder test checks file names instead of requiring the folders to be empty | 1, 8 |
| Quote window starts at the position's `splits_through`; cache keyed by ticker and window | 5 |
| Entry price compared with the previous close (3x rule) before a position is opened | 5, 6 |
| Displayed money figures are reconciled so that parts always sum to totals; the `portfolio.json` example agrees | 3, 5 |
| Only the strict grammar is a command; other owner issues are left alone | 2.11, 6 |
| Every decided issue is recorded; an issue can act at most once | 3, 6 |
| A failure to list issues does not stop valuation and is reported; failed replies raise a warning | 2.14, 3, 7 |
| The `score` job no longer holds `pages: write` | 6 |
| Loader: absent only if every source says 404; skip link keeps the view; folds keep their state; money columns size to content; closed positions expand | 7 |
