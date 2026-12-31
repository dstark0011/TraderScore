import test from "node:test";
import assert from "node:assert/strict";
import * as L from "../../docs/logic.js";

const NOW = Date.UTC(2026, 11, 31, 12, 0, 0);

test("owner and repo come from a Pages URL", () => {
  assert.deepEqual(L.repoFromLocation("dstark0011.github.io", "/TraderScore/"),
    { owner: "dstark0011", repo: "TraderScore" });
  assert.deepEqual(L.repoFromLocation("Someone.GitHub.io", "/fork/index.html"),
    { owner: "someone", repo: "fork" });
});

test("owner and repo fall back to the constants elsewhere", () => {
  const fallback = { owner: "dstark0011", repo: "TraderScore" };
  assert.deepEqual(L.repoFromLocation("localhost", "/"), fallback);
  assert.deepEqual(L.repoFromLocation("example.com", "/x/y"), fallback);
  assert.deepEqual(L.repoFromLocation("dstark0011.github.io", "/"), fallback);
  assert.deepEqual(L.repoFromLocation("", ""), fallback);
  assert.deepEqual(L.repoFromLocation("evilgithub.io", "/x/"), fallback);
});

test("data is read from raw.githubusercontent.com first, then Pages; local is relative only", () => {
  assert.deepEqual(L.dataUrls("latest.json", "dstark0011.github.io", "/TraderScore/"), [
    "https://raw.githubusercontent.com/dstark0011/TraderScore/main/docs/data/latest.json",
    "data/latest.json"]);
  assert.deepEqual(L.dataUrls("latest.json", "localhost", "/"), ["data/latest.json"]);
  assert.deepEqual(L.dataUrls("x.json", "127.0.0.1", "/"), ["data/x.json"]);
  assert.equal(L.dataUrls("x.json", "example.com", "/")[0],
    "https://raw.githubusercontent.com/dstark0011/TraderScore/main/docs/data/x.json");
});

test("issue URL is encoded", () => {
  const url = L.issueUrl("dstark0011", "TraderScore", "track", "NXT.L");
  assert.ok(url.startsWith("https://github.com/dstark0011/TraderScore/issues/new?title=track%20NXT.L&body="));
  const parsed = new URL(url);
  assert.equal(parsed.searchParams.get("title"), "track NXT.L");
  assert.equal(parsed.searchParams.get("body"),
    "Submit this issue to open a simulated \u00a3500 position. No real money is involved.");
  assert.ok(url.includes("%C2%A3500"));
  const odd = new URL(L.issueUrl("o", "r", "untrack", "A&B=C #1"));
  assert.equal(odd.searchParams.get("title"), "untrack A&B=C #1");
  assert.equal(odd.searchParams.get("body").includes("close the simulated position"), true);
  assert.equal(new URL(L.issueUrl("o", "r", "anything", "X")).searchParams.get("title"), "track X");
  assert.equal(L.actionsUrl("o", "r"), "https://github.com/o/r/actions");
  assert.equal(L.yahooUrl("BRK-B"), "https://finance.yahoo.com/quote/BRK-B");
});

test("pillar points sum to the score", () => {
  const points = L.pillarPoints({ quality: 88.2, value: 71.5, momentum: 64.0 });
  assert.deepEqual(points.map((p) => p.weight), [0.4, 0.35, 0.25]);
  const sum = points.reduce((a, p) => a + p.points, 0);
  assert.equal(Math.round(sum * 10) / 10, 76.3);
  for (const [q, v, m] of [[0, 0, 0], [100, 100, 100], [50, 12.5, 99.9], [33.3, 66.6, 1.1]]) {
    const total = L.pillarPoints({ quality: q, value: v, momentum: m })
      .reduce((a, p) => a + p.points, 0);
    assert.ok(Math.abs(total - (0.4 * q + 0.35 * v + 0.25 * m)) < 1e-9);
  }
  assert.equal(L.pillarPoints(null)[0].points, null);
});

test("money", () => {
  assert.equal(L.fmtMoney(1052.99), "\u00a31,052.99");
  assert.equal(L.fmtMoney(500), "\u00a3500.00");
  assert.equal(L.fmtMoney(52.99, true), "+\u00a352.99");
  assert.equal(L.fmtMoney(-7.33, true), "\u2212\u00a37.33");
  assert.equal(L.fmtMoney(-7.33), "\u2212\u00a37.33");
  assert.equal(L.fmtMoney(0, true), "\u00a30.00");
  assert.equal(L.fmtMoney(-0.001, true), "\u00a30.00");
  assert.equal(L.fmtMoney(1234567.891), "\u00a31,234,567.89");
  assert.equal(L.fmtPounds(1052.99), "\u00a31,053");
  assert.equal(L.fmtCap(14.5e9), "\u00a314.5bn");
  assert.equal(L.fmtCap(2.5e12), "\u00a32.50tn");
  assert.equal(L.fmtCap(950e6), "\u00a3950m");
});

test("null and bad values format as a dash", () => {
  for (const bad of [null, undefined, NaN, Infinity, "12", {}]) {
    assert.equal(L.fmtMoney(bad), "\u2013");
    assert.equal(L.fmtPct(bad), "\u2013");
    assert.equal(L.fmtPrice(bad, "USD"), "\u2013");
    assert.equal(L.fmtScore(bad), "\u2013");
    assert.equal(L.fmtPts(bad), "\u2013");
    assert.equal(L.fmtCap(bad), "\u2013");
    assert.equal(L.netDebtText(bad), "\u2013");
  }
  assert.equal(L.fmtDate(null), "\u2013");
  assert.equal(L.fmtDate("2026-02-31"), "\u2013");
  assert.equal(L.fmtDate("<b>"), "\u2013");
});

test("percent uses a true minus sign", () => {
  assert.equal(L.fmtPct(0.0207, true), "+2.07%");
  assert.equal(L.fmtPct(-0.024, true), "\u22122.40%");
  assert.equal(L.fmtPct(0.061, false, 1), "6.1%");
  assert.equal(L.fmtPct(-0.00001, true), "0.00%");
  assert.equal(L.fmtTimes(1.08), "1.08\u00d7");
  assert.equal(L.netDebtText(0.9), "0.9\u00d7");
  assert.equal(L.netDebtText(-1.2), "Net cash");
});

test("pence and other currencies", () => {
  assert.equal(L.fmtPrice(12345, "GBp"), "12,345p");
  assert.equal(L.fmtPrice(987.5, "GBp"), "987.5p");
  assert.equal(L.fmtPrice(100.25, "GBX"), "100.25p");
  assert.equal(L.fmtPrice(123.45, "GBP"), "\u00a3123.45");
  assert.equal(L.fmtPrice(220, "USD"), "US$220.00");
  assert.equal(L.fmtPrice(123.45, "not a currency"), "123.45 not a currency");
  assert.equal(L.fmtPrice(123.45, null), "123.45");
  assert.equal(L.fmtPrice(-5, "XYZ1"), "\u22125.00 XYZ1");
});

test("scores", () => {
  assert.equal(L.fmtScore(76.3), "76.3");
  assert.equal(L.fmtScore(80), "80.0");
  assert.equal(L.fmtPts(76.3), "76");
  assert.equal(L.fmtPts(99.5), "100");
});

test("dates", () => {
  assert.equal(L.fmtDate("2026-12-31"), "31 Dec 2026");
  assert.equal(L.fmtDate("2026-01-05T06:31:10Z"), "5 Jan 2026");
  assert.equal(L.fmtShortDate("2026-12-02"), "2 Dec");
  assert.equal(L.fmtLongDay("2026-12-31"), "Thursday 31 December");
  assert.equal(L.daysBetween("2026-12-25", NOW), 6);
  assert.equal(L.daysBetween("2026-12-31", NOW), 0);
  assert.equal(L.daysBetween("nonsense", NOW), null);
});

test("movement markers do not rely on colour", () => {
  assert.deepEqual(L.moveMarker({ status: "up", delta: 2 }), { text: "\u25b22", kind: "up", label: "Up 2" });
  assert.deepEqual(L.moveMarker({ status: "down", delta: -3 }), { text: "\u25bc3", kind: "down", label: "Down 3" });
  assert.deepEqual(L.moveMarker({ status: "new", delta: null }), { text: "N", kind: "new", label: "New today" });
  assert.deepEqual(L.moveMarker({ status: "same", delta: 0 }), { text: "\u2013", kind: "same", label: "No change" });
  assert.equal(L.moveMarker({ status: "first" }).text, "");
  assert.equal(L.moveMarker(null).label, "");
  assert.equal(L.movementText({ status: "up", delta: 2, days_in_top10: 6 }), "Up 2, day 6 in the top 10");
  assert.equal(L.movementText({ status: "new", days_in_top10: 1 }), "New today, day 1 in the top 10");
  assert.equal(L.movementText({ status: "same", delta: 0, days_in_top10: 61 }), "No change, day 60+ in the top 10");
  assert.equal(L.movementText({ status: "first", days_in_top10: null }), "");
  assert.equal(L.plMarker(10).arrow, "\u25b2");
  assert.equal(L.plMarker(-10).arrow, "\u25bc");
  assert.equal(L.plMarker(0).kind, "flat");
});

test("plain words for flags and reasons", () => {
  assert.equal(L.flagText("one_off_cash"),
    "Cash flow looks distorted by a one-off, so cash measures were left out");
  // Never flags on a scored company: such companies are not scored at all.
  assert.ok(L.flagText("one_off_income").startsWith("Data note:"));
  assert.ok(L.flagText("price_glitch").startsWith("Data note:"));
  assert.equal(L.reasonText("one_off_income"), "profit above EBITDA, which points to a one-off gain");
  assert.equal(L.reasonText("price_glitch"), "a one-day price move of more than threefold");
  assert.equal(L.reasonText("data_error"), "figures could not be processed");
  assert.ok(L.flagText("missing:cash_conv").includes("neutral 50"));
  assert.equal(L.flagText("brand_new"), "Data note: brand new");
  assert.equal(L.reasonText("high_debt"), "net debt of three times EBITDA or more");
  assert.equal(L.reasonText("something_else"), "something else");
  assert.deepEqual(L.topReasons({ small_cap: 41, negative_fcf: 120, high_debt: 210, x: 0 }, 2)
    .map((r) => [r.reason, r.count]), [["high_debt", 210], ["negative_fcf", 120]]);
  assert.deepEqual(L.topReasons(null), []);
  assert.deepEqual(L.savedIndices({ sp500: { source: "live" }, nikkei225: { source: "cached", date: "2026-12-30" } }),
    [{ name: "nikkei225", source: "cached", date: "2026-12-30" }]);
});

test("page states", () => {
  const empty = L.stateNotices(null, null, NOW);
  assert.equal(empty.length, 1);
  assert.equal(empty[0].kind, "empty");
  assert.ok(empty[0].text.startsWith("No results yet. In the repository, open Actions, choose Daily scores"));
  const failed = L.stateNotices(null, { ok: false, message: "Only 12 companies could be scored." }, NOW);
  assert.equal(failed[1].text, "Last attempt: Only 12 companies could be scored.");

  const latest = { run_date: "2026-12-31", provisional: false };
  assert.deepEqual(L.stateNotices(latest, { ok: true }, NOW), []);
  assert.deepEqual(L.stateNotices(latest, null, NOW), []);
  assert.equal(L.stateNotices({ ...latest, provisional: true }, { ok: true, universe: { coverage: 0.456 } }, NOW)[0].text,
    "Early results: 46% of companies have data so far. Ranks will shift until this passes 80%.");
  assert.equal(L.stateNotices({ run_date: "2026-12-30" }, { ok: false, last_published: "2026-12-30" }, NOW)[0].text,
    "Today\u2019s update did not finish. Showing results from 30 Dec 2026.");
  assert.equal(L.stateNotices({ run_date: "2026-12-25" }, { ok: true }, NOW)[0].text,
    "These results are 6 days old. Check the Actions page.");
  assert.deepEqual(L.stateNotices({ run_date: "2026-12-27" }, { ok: true }, NOW), []);
});

test("pending requests expire after 30 minutes", () => {
  const list = L.addPending([], "NXT.L", "track", NOW);
  assert.equal(L.isPending(list, "NXT.L", "track", NOW + 60_000, []), true);
  assert.equal(L.isPending(list, "NXT.L", "track", NOW + 29 * 60_000, new Set()), true);
  assert.equal(L.isPending(list, "NXT.L", "track", NOW + 30 * 60_000, []), false);
  assert.equal(L.isPending(list, "NXT.L", "untrack", NOW + 60_000, ["NXT.L"]), false);
  assert.equal(L.isPending(list, "AAPL", "track", NOW + 60_000, []), false);
});

test("pending ends as soon as the portfolio reflects it", () => {
  const tracked = L.addPending([], "NXT.L", "track", NOW);
  assert.equal(L.isPending(tracked, "NXT.L", "track", NOW + 1000, ["NXT.L"]), false);
  const untracked = L.addPending(tracked, "NXT.L", "untrack", NOW);
  assert.equal(untracked.length, 1);
  assert.equal(L.isPending(untracked, "NXT.L", "untrack", NOW + 1000, ["NXT.L"]), true);
  assert.equal(L.isPending(untracked, "NXT.L", "untrack", NOW + 1000, []), false);
});

test("pending storage is cleaned of junk", () => {
  const junk = [null, 5, { ticker: 1 }, { ticker: "A", action: "x", at: NOW },
    { ticker: "B", action: "track", at: "soon" }, { ticker: "C", action: "track", at: NOW + 99999 },
    { ticker: "D", action: "track", at: NOW - 1000 }];
  assert.deepEqual(L.cleanPending(junk, NOW), [{ ticker: "D", action: "track", at: NOW - 1000 }]);
  assert.deepEqual(L.cleanPending("nonsense", NOW), []);
});

test("all-companies rows and search", () => {
  const scores = { schema: 1, run_date: "2026-12-31",
    columns: ["rank", "ticker", "name", "region", "sector", "score", "quality", "value", "momentum"],
    rows: [[1, "NXT.L", "NEXT plc", "UK", "Consumer Cyclical", 76.3, 88.2, 71.5, 64.0],
      [2, "ABC", "Example Corp", "US", "Industrials", 75.9, 80, 70, 77], "junk", [3]] };
  const rows = L.scoreRows(scores);
  assert.equal(rows.length, 2);
  assert.deepEqual(rows[0], { rank: 1, ticker: "NXT.L", name: "NEXT plc", region: "UK",
    sector: "Consumer Cyclical", score: 76.3, pillars: { quality: 88.2, value: 71.5, momentum: 64.0 } });
  assert.deepEqual(L.filterScores(rows, " next ").map((r) => r.ticker), ["NXT.L"]);
  assert.deepEqual(L.filterScores(rows, "abc").map((r) => r.ticker), ["ABC"]);
  assert.deepEqual(L.filterScores(rows, "e").length, 2);
  assert.equal(L.filterScores(rows, "").length, 2);
  assert.equal(L.filterScores(rows, "zzz").length, 0);
  assert.deepEqual(L.scoreRows(null), []);
  assert.deepEqual(L.scoreRows({ columns: ["a"], rows: [[1]] }), []);
});

test("chart with no points", () => {
  for (const rows of [[], null, undefined, [["bad", 1, 2, 3]], [["2026-12-30", null, 500, 1]]]) {
    const m = L.chartModel(rows);
    assert.equal(m.kind, "empty");
    assert.deepEqual(m.points, []);
    assert.equal(m.valuePath, "");
  }
});

test("chart with one point draws a dot and a note", () => {
  const m = L.chartModel([["2026-12-30", 500, 500, 1]]);
  assert.equal(m.kind, "single");
  assert.equal(m.points.length, 1);
  assert.equal(m.valuePath, "");
  assert.equal(m.note, "The chart starts building tomorrow");
  assert.equal(m.points[0].x, 50 + (390 - 50 - 92) / 2);
  assert.equal(m.endLabels.length, 2);
  assert.ok(m.points[0].y > m.pad.top && m.points[0].y < m.height - m.pad.bottom);
  assert.ok(m.summary.includes("\u00a3500.00"));
});

test("chart with many points", () => {
  const rows = [];
  for (let d = 1; d <= 30; d += 1) {
    rows.push([`2026-12-${String(d).padStart(2, "0")}`, 1000 + d * 3, d < 10 ? 1000 : 1500, 2]);
  }
  const m = L.chartModel(rows, "all", { width: 390, height: 190 });
  assert.equal(m.kind, "line");
  assert.equal(m.points.length, 30);
  assert.ok(m.valuePath.startsWith("M50 "));
  assert.equal(m.valuePath.split("L").length, 30);
  assert.ok(m.putPath.includes("H") && m.putPath.includes("V"));
  assert.deepEqual(m.xLabels, ["1 Dec", "30 Dec"]);
  assert.equal(m.yTicks.length, 3);
  for (const p of m.points) {
    assert.ok(Number.isFinite(p.x) && Number.isFinite(p.y) && Number.isFinite(p.putY));
    assert.ok(p.x >= 50 && p.x <= 298);
    assert.ok(p.y >= m.pad.top && p.y <= m.height - m.pad.bottom);
    assert.ok(p.putY >= m.pad.top && p.putY <= m.height - m.pad.bottom);
  }
  assert.equal(m.points[0].x, 50);
  assert.equal(m.points[29].x, 298);
  assert.deepEqual(m.endLabels.map((l) => l.text), ["Value \u00a31,090", "Put in \u00a31,500"]);
  assert.ok(Math.abs(m.endLabels[0].y - m.endLabels[1].y) >= 14);
  assert.ok(m.points[29].y < m.points[0].y);          // higher value is drawn higher up
  assert.ok(m.lo < 1000 && m.hi > 1500);              // covers both lines, with padding
  assert.ok(m.summary.startsWith("Line chart of total paper value from 1 Dec 2026 to 30 Dec 2026."));
  assert.equal(L.nearestPoint(m.points, 0), 0);
  assert.equal(L.nearestPoint(m.points, 999), 29);
  assert.equal(L.nearestPoint(m.points, m.points[7].x + 1), 7);
  assert.equal(L.nearestPoint([], 5), -1);
});

test("chart ranges", () => {
  const rows = [["2026-06-01", 500, 500, 1], ["2026-09-30", 510, 500, 1], ["2026-10-01", 512, 500, 1],
    ["2026-11-30", 520, 500, 1], ["2026-12-01", 521, 500, 1], ["2026-12-31", 530, 500, 1]];
  assert.equal(L.chartModel(rows, "all").points.length, 6);
  assert.equal(L.chartModel(rows, "3m").points.length, 5);
  assert.equal(L.chartModel(rows, "1m").points.length, 3);
  assert.equal(L.chartModel(rows.slice().reverse(), "1m").points[0].date, "2026-11-30");
});

test("chart with a flat line keeps a minimum range of ten pounds", () => {
  const m = L.chartModel([["2026-12-29", 500, 500, 1], ["2026-12-30", 500, 500, 1], ["2026-12-31", 500, 500, 1]]);
  assert.equal(m.kind, "line");
  assert.ok(m.hi - m.lo >= 10);
  for (const p of m.points) {
    assert.ok(Number.isFinite(p.y));
    assert.equal(p.y, m.points[0].y);
    assert.equal(p.y, p.putY);
  }
  assert.equal(Math.abs(m.endLabels[0].y - m.endLabels[1].y), 14);     // labels kept apart
  assert.ok(m.endLabels[0].y < m.endLabels[1].y);
  assert.ok(Math.abs(m.points[0].y - (m.pad.top + (m.height - m.pad.top - m.pad.bottom) / 2)) < 0.2);
});

// ---- defect 7: a failed read must not look like "no file yet" --------------------------

const OK = { state: "ok", data: { schema: 1, n: 1 } };
const MISSING = { state: "missing" };
const ERROR = { state: "error" };

test("a file is absent only when every source answered 404", () => {
  assert.deepEqual(L.mergeLoads([MISSING, MISSING]), MISSING);
  assert.deepEqual(L.mergeLoads([MISSING]), MISSING);                 // localhost: one source
  assert.deepEqual(L.mergeLoads([ERROR, MISSING]), ERROR);            // raw down, Pages copy 404
  assert.deepEqual(L.mergeLoads([MISSING, ERROR]), ERROR);
  assert.deepEqual(L.mergeLoads([ERROR, ERROR]), ERROR);
  assert.deepEqual(L.mergeLoads([]), ERROR);
  assert.deepEqual(L.mergeLoads(null), ERROR);
});

test("the first source that works wins, whatever the others said", () => {
  assert.equal(L.mergeLoads([OK]), OK);
  assert.equal(L.mergeLoads([ERROR, OK]), OK);
  assert.equal(L.mergeLoads([MISSING, OK]), OK);
  const second = { state: "ok", data: { schema: 1, n: 2 } };
  assert.equal(L.mergeLoads([OK, second]), OK);
});

test("a failed load keeps what was shown and raises the network notice", () => {
  const held = { data: { open: [{ ticker: "NXT.L" }] }, seen: true };
  assert.deepEqual(L.applyLoad(held, L.mergeLoads([ERROR, MISSING])),
    { data: held.data, seen: true, failed: true });
  assert.deepEqual(L.applyLoad(held, MISSING), { data: null, seen: true, failed: false });
  assert.deepEqual(L.applyLoad(held, OK), { data: OK.data, seen: true, failed: false });
  // Nothing held yet: still "not seen", so the view does not claim that nothing is tracked.
  assert.deepEqual(L.applyLoad({ data: null, seen: false }, ERROR),
    { data: null, seen: false, failed: true });
  assert.deepEqual(L.applyLoad(null, ERROR), { data: null, seen: false, failed: true });
});

// ---- defect 8: the skip link must not change the view ----------------------------------

test("only a view name in the hash changes the view", () => {
  assert.equal(L.viewFromHash("#portfolio", "top"), "portfolio");
  assert.equal(L.viewFromHash("#all", "portfolio"), "all");
  assert.equal(L.viewFromHash("#top", "all"), "top");
  for (const view of L.VIEWS) {
    assert.equal(L.viewFromHash("#main", view), view);     // the skip link's target
    assert.equal(L.viewFromHash("#pf-detail-12", view), view);
    assert.equal(L.viewFromHash("", view), view);
  }
  assert.equal(L.viewFromHash("", undefined), "top");
  assert.equal(L.viewFromHash("#main", "nonsense"), "top");
  assert.equal(L.viewFromHash(null, null), "top");
});

// ---- defect 9: folds stay as the reader left them --------------------------------------

test("fold state is kept outside the DOM and per fold", () => {
  let folds = {};
  assert.equal(L.isFoldOpen(folds, "closed"), false);      // collapsed by default
  const opened = L.setFold(folds, "closed", true);
  assert.notEqual(opened, folds);
  assert.deepEqual(folds, {});                             // not changed in place
  folds = L.setFold(opened, "coverage", true);
  assert.equal(L.isFoldOpen(folds, "closed"), true);
  assert.equal(L.isFoldOpen(folds, "coverage"), true);
  folds = L.setFold(folds, "closed", false);
  assert.equal(L.isFoldOpen(folds, "closed"), false);
  assert.equal(L.isFoldOpen(folds, "coverage"), true);
  assert.equal(L.isFoldOpen(null, "x"), false);
  assert.equal(L.isFoldOpen({ x: "yes" }, "x"), false);
});

// ---- provisional runs with a stated cause ----------------------------------------------

test("a published run that names a missing rate or index shows that message", () => {
  const latest = { run_date: "2026-12-31", provisional: true };
  const message = "No exchange rate for USD was available, so 220 companies that need it " +
    "could not be scored. These results are provisional.";
  const status = { ok: true, message, last_published: "2026-12-31", universe: { coverage: 0.95 } };
  assert.deepEqual(L.stateNotices(latest, status, NOW).map((n) => n.text), [message]);
  // Low coverage as well: both are said.
  const both = L.stateNotices(latest, { ...status, universe: { coverage: 0.5 } }, NOW);
  assert.equal(both.length, 2);
  assert.ok(both[0].text.startsWith("Early results: 50%"));
  assert.equal(both[1].text, message);
  // A message from a run that was not the one on screen is not attached to it.
  const stale = L.stateNotices(latest, { ...status, last_published: "2026-12-30" }, NOW);
  assert.ok(stale.every((n) => n.text !== message));
  assert.equal(stale.length, 1);
});

test("portfolio notice when tracking requests could not be read", () => {
  assert.deepEqual(L.portfolioNotices(null), []);
  assert.deepEqual(L.portfolioNotices({ open: [] }), []);
  assert.deepEqual(L.portfolioNotices({ issues_status: { ok: true, message: null } }), []);
  const shown = L.portfolioNotices({ issues_status: { ok: false, message: "x" } });
  assert.equal(shown.length, 1);
  assert.ok(shown[0].text.includes("could not be read"));
});
