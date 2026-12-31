# TraderScore

A personal research tool. Once a day it scores about 1,700 large listed companies
(FTSE 350, S&P 500, STOXX Europe 600, and the main Japanese, Hong Kong, Singapore and
Australian indices) with one model score from 0 to 100, and shows the top 10 as a league
table on a phone-friendly page. A **+** button opens a **simulated** £500 position so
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

## What runs where

| Where | What |
|---|---|
| GitHub, in public | **Scoring only.** `.github/workflows/daily.yml` runs at about 05:40 UTC, Tuesday to Saturday: it fetches lists from Wikipedia and data from Yahoo Finance, scores, and commits JSON to `docs/data/`: the table, every score, and the latest closing prices and exchange rates. `tests.yml` runs the unit tests on code pushes. |
| GitHub Pages | The static page in `docs/`. |
| Your phone | **The paper portfolio.** Which companies you track, at what price and how they have done is kept in that browser's own storage for the site, and all the sums are done in the page. None of it is sent to this repository or to anyone else. |
| A private repo of yours (optional) | A backup copy of the paper portfolio, written by the page itself with a token that only you hold. |

The repository is public, so the code and the scores can be read by anyone. Nothing in
it says what you track.

## One-time setup

1. **Make the repository public.** Settings > General > Danger Zone > Change visibility.
   (Free GitHub Pages needs a public repository. Scores and code become visible; your
   paper portfolio is not in it.)
2. **Turn on Pages.** Settings > Pages > Source "Deploy from a branch" > branch **main**,
   folder **/docs**, Save.
3. **Let Actions write.** Settings > Actions > General > Workflow permissions >
   **Read and write permissions**, Save.
4. **First run.** Actions > **Daily scores** > Run workflow, leaving the box blank. Allow
   roughly 45 to 90 minutes. Until it finishes the page says "No results yet". If it then
   says "Early results", run it again once the first has finished; two or three runs
   usually cover every company. After that it runs by itself.
5. **On the phone.** Open `https://dstark0011.github.io/TraderScore/` in Chrome, then
   menu > **Add to Home screen**. Always open it the same way afterwards: the portfolio
   belongs to that browser.
6. **Optional backup.** See "Backup" below.

## Tracking

- Tap **+** beside a company, in **TABLE** or in **ALL**. A simulated £500 position opens
  at once at the latest published closing price, converted to pounds at the published
  rate. The button turns into a solid **£**.
- **MY £500s** shows the total, each position, and a chart of the total.
- To stop, tap the **£**, or **Stop tracking** inside the position. You are asked first,
  because it happens at once and cannot be undone. The position closes at the latest
  published close and its result stays in your totals.
- The chart has one point for each day's prices that the app has seen. Days on which you
  do not open the app have no point; the line simply joins the days it has.
- A company whose price is missing, more than 10 days old, or has just moved more than
  threefold in a day keeps its last value and says so. Such a price cannot open a position.

## Backup

Without a backup the portfolio exists **only in that browser on that phone**. Clearing the
browser's site data, uninstalling the browser or changing phone loses it. There are two
ways to keep a copy, both at the bottom of **MY £500s**:

**A file.** *Export file* downloads the portfolio as JSON. *Import file* reads one back,
shows what it holds and asks before replacing what is on the phone.

**A private GitHub repo.**

1. On github.com create a new repository of your own and set it to **Private**, for
   example `traderscore-backup`. A public repository is refused by the app.
2. Settings (your account) > Developer settings > Personal access tokens >
   **Fine-grained tokens** > Generate new token. Repository access: **Only select
   repositories**, and choose that one repository. Permissions > Repository permissions >
   **Contents: Read and write**. Nothing else. Choose an expiry you are happy with.
3. In the app, MY £500s > Backup: enter the repo as `owner/name` and paste the token,
   then **Check and save**. The app checks that the token works and that the repository
   is private before it keeps anything.

After that the app writes one file, `traderscore-portfolio.json`, to that repository:

- **weekly, when you open the app**: a web page cannot run in the background, so "weekly"
  means that when the app is opened and the last successful backup is 7 or more days old
  (or there has never been one), it backs up once, without holding up the page;
- a few seconds after each Track or Stop tracking;
- when you press **Back up now**.

*Restore from backup* reads the file, shows what it holds and asks before replacing what is
on the phone. On a new phone: enter the repo and token, and the app offers the backup it
finds. *Remove token from this phone* deletes the token and repo name from the phone; to
cancel the token itself, delete it on github.com. Each backup is a commit, so earlier
versions stay in that repository's history.

An automatic backup never replaces a different portfolio, one with later changes, or a full
one with an empty one; it says so, and **Back up now** asks before replacing. If a backup
fails (wrong or expired token, no access, no connection) the app says why; nothing on the
phone is lost or blocked. Use one phone at a time: two phones backing up to the same file
overwrite each other.

## Limits, stated plainly

- **The portfolio is on the phone.** Unless you export it or set up the backup, it exists
  nowhere else. Private browsing, or a browser set to clear site data, will not keep it;
  the app says so and switches tracking off rather than pretend.
- **The token is stored on the phone**, in the browser's storage for this site, unencrypted,
  as any website's saved data is. Anyone who can unlock the phone and open the browser's
  developer tools, or any script that ever ran on this site's address, could read it. This
  is why it should be a fine-grained token limited to the one backup repository with
  Contents access only: if it leaked, that one private repository is all it reaches. The
  token is sent only to `api.github.com`, in a request header; it is never put in an
  address, an exported file or a backup, and the page's content policy lets it connect
  only to its own site, `raw.githubusercontent.com` (the scores) and `api.github.com`.
- **The scores are public.** So are the closing prices and exchange rates the page uses.
- **Nothing has been back-tested.** The formula and weights are judgement. There is no
  evidence here that a high score leads to a higher return.
- **Not advice.** A research tool for one person.
- There is no service worker and no offline copy: the page always asks for the latest
  data, so it cannot show stale scores as if they were new, and it needs a connection.
- Yahoo data is unofficial and free. It may be wrong, late or blocked, especially from
  GitHub's shared machines. The page shows the gaps but cannot fix them.
- The checks catch impossible values, not plausible wrong ones. The top of any ranking
  attracts data errors, so check a company's accounts before relying on its place.
- It uses today's index members and trailing results only. It knows nothing of forecasts,
  news, management or accounting problems.
- "Asia-Pacific" means Japan, Hong Kong, Singapore and Australia only.
- Percentiles are relative: a good score in a weak sector means better than its peers.
- Fundamentals can be about a week old, or up to 45 days if refreshes fail.
- Paper positions use the last completed close, a price that could not have been dealt at
  afterwards, and leave out dividends, dealing costs, spreads, stamp duty and tax. Real
  results would differ. Prices are published once a day, so a position opened in the
  afternoon still starts at the previous close.
- Banks and other companies the model never scores are not in the table and cannot be
  tracked from the app.
- GitHub may start scheduled runs late or skip one, and Wikipedia pages can change layout;
  the app then falls back to its last good company list.

## Running it locally

```
pip install -r requirements-dev.txt
pytest -q                        # no test uses the network
node --test tests/js/*.test.mjs
python -m traderscore score      # a real run: needs Wikipedia and Yahoo Finance
python -m http.server -d docs    # preview the page at http://localhost:8000
```

## Licences

The Barlow typefaces in `docs/fonts/` are under the SIL Open Font License; see
`docs/fonts/OFL.txt`.
