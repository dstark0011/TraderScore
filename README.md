# TraderScore

A personal research tool. Once a day it scores about 1,700 large listed companies
(FTSE 350, S&P 500, STOXX Europe 600, and the main Japanese, Hong Kong, Singapore and
Australian indices) with one model score from 0 to 100, and shows the top 10 as a league
table on a phone-friendly page. A Track button opens a **simulated** £500 position so
the paper profit or loss can be followed. No real money, no broker.

**This is not financial advice.** The score is the output of a simple model fed with free
data that may be wrong or late. It is a screen result, nothing more.

## How the score works

- 40% quality (returns on equity and assets, operating margin, cash conversion)
- 35% value (free cash flow yield, earnings yield, EBITDA to enterprise value)
- 25% momentum (12-month price change leaving out the latest month, and 6-month change)

Each measure is ranked as a percentile within the company's sector. Banks, insurers, other
financials and property companies are left out, as are companies under £1bn, with no free
cash flow, or with net debt of three times EBITDA or more. The full rules are in
[DESIGN.md](DESIGN.md); every constant is in `traderscore/config.py`.

## How it runs

Everything runs on GitHub, at no cost for a public repository.

| Part | What it does |
|---|---|
| `.github/workflows/daily.yml` | About 05:40 UTC, Tuesday to Saturday: fetch lists from Wikipedia and data from Yahoo Finance, score, commit JSON to `docs/data/`, then value the paper positions |
| `.github/workflows/track.yml` | When the owner opens an issue titled `track TICKER` or `untrack TICKER`: open or close a paper position, reply and close the issue |
| `.github/workflows/tests.yml` | Unit tests on code pushes |
| `docs/` | The static page, served by GitHub Pages |

## One-time setup

1. The repository must be **public** (free Pages). The code, scores and paper portfolio
   will be visible to anyone.
2. Settings > Actions > General > Workflow permissions > **Read and write permissions**, Save.
3. Settings > Pages > Source "Deploy from a branch" > branch **main**, folder **/docs**, Save.
4. Settings > General > Features: check **Issues** is on.

## First run (bootstrap)

5. Actions > **Daily scores** > Run workflow, leaving the box blank. Allow roughly 45 to 90
   minutes. Until it finishes the page says "No results yet".
6. If the page says "Early results", run it again once the first has finished. Usually two
   or three runs are enough to cover every company.
7. Open `https://dstark0011.github.io/TraderScore/` in Chrome on the phone, then
   menu > Add to Home screen.
8. Sign in to github.com in that browser.
9. Test one Track. It should be answered and closed within a few minutes.

After that it runs by itself.

## How Track works

- Tap **+** beside a company. GitHub opens with an issue already titled `track NXT.L`.
  Press **Create**.
- A workflow reads the title, opens a simulated £500 position at the last completed
  closing price, saves it to `docs/data/portfolio.json`, comments on the issue and closes it.
  The button turns into a solid **£** and the position appears under **MY £500s** a few
  minutes later.
- To stop, open the position under MY £500s and tap **Stop tracking** (an issue titled
  `untrack NXT.L`). The position is closed at the last completed close and the result is
  kept in the totals.
- Only issues opened by the repository owner are acted on. Anyone else's are ignored.
- If the GitHub app opens instead of the browser and the title is blank, type it by hand.
- Any company in the lists can be tracked from the **ALL** tab, not just the top 10.

## Running it locally

```
pip install -r requirements-dev.txt
pytest -q                        # no test uses the network
node --test tests/js/*.test.mjs
python -m traderscore score      # a real run: needs Wikipedia and Yahoo Finance
python -m http.server -d docs    # preview the page at http://localhost:8000
```

## Limitations

- Yahoo data is unofficial and free. It may be wrong, late or blocked, especially from
  GitHub's shared machines. The page shows the gaps but cannot fix them.
- The checks catch impossible values, not plausible wrong ones. The top of any ranking
  attracts data errors, so check a company's accounts before relying on its place.
- The formula and weights are judgement. They are not fitted or back-tested, and there is
  no evidence here that a high score leads to a higher return.
- It uses today's index members and trailing results only. It knows nothing of forecasts,
  news, management or accounting problems.
- "Asia-Pacific" means Japan, Hong Kong, Singapore and Australia only.
- Percentiles are relative: a good score in a weak sector means better than its peers.
- Fundamentals can be about a week old, or up to 45 days if refreshes fail.
- Paper positions use the last completed close, a price that could not have been dealt at
  afterwards, and leave out dividends, dealing costs, spreads, stamp duty and tax. Real
  results would differ.
- GitHub may start scheduled runs late or skip one, and Wikipedia pages can change layout;
  the app then falls back to its last good company list.

## Licences

The Barlow typefaces in `docs/fonts/` are under the SIL Open Font License; see
`docs/fonts/OFL.txt`.
