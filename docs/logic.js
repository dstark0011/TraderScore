// PURE helpers: formatting, URLs, state text and chart geometry. No DOM, no fetch.

export const DEFAULT_OWNER = "dstark0011";
export const DEFAULT_REPO = "TraderScore";
export const BRANCH = "main";
export const PENDING_MS = 30 * 60 * 1000;
export const STALE_AFTER_DAYS = 4;
export const WEIGHTS = { quality: 0.4, value: 0.35, momentum: 0.25 };
export const PAGE_SIZE = 25;
export const PROVISIONAL_BELOW = 0.8;
export const VIEWS = ["top", "portfolio", "all"];

const MINUS = "\u2212";
const DASH = "\u2013";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

// ---------------------------------------------------------------- repository and URLs

export function repoFromLocation(hostname, pathname) {
  const host = String(hostname || "").toLowerCase();
  if (host.endsWith(".github.io")) {
    const owner = host.split(".")[0];
    const repo = String(pathname || "").split("/")[1];
    if (owner && repo) return { owner, repo };
  }
  return { owner: DEFAULT_OWNER, repo: DEFAULT_REPO };
}

export function isLocalHost(hostname) {
  const host = String(hostname || "").toLowerCase();
  return host === "" || host === "localhost" || host === "127.0.0.1" || host === "[::1]" ||
    host.endsWith(".localhost");
}

// URLs to try, in order: raw.githubusercontent.com first, then the copy on Pages.
export function dataUrls(file, hostname, pathname) {
  const relative = "data/" + file;
  if (isLocalHost(hostname)) return [relative];
  const { owner, repo } = repoFromLocation(hostname, pathname);
  return [`https://raw.githubusercontent.com/${owner}/${repo}/${BRANCH}/docs/data/${file}`, relative];
}

export const ISSUE_BODY = {
  track: "Submit this issue to open a simulated \u00a3500 position. No real money is involved.",
  untrack: "Submit this issue to close the simulated position. No real money is involved.",
};

export function issueUrl(owner, repo, action, ticker) {
  const verb = action === "untrack" ? "untrack" : "track";
  return `https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/issues/new` +
    `?title=${encodeURIComponent(verb + " " + ticker)}&body=${encodeURIComponent(ISSUE_BODY[verb])}`;
}

export function actionsUrl(owner, repo) {
  return `https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/actions`;
}

export function yahooUrl(ticker) {
  return "https://finance.yahoo.com/quote/" + encodeURIComponent(ticker);
}

// ---------------------------------------------------------------------------- numbers

function isNum(x) {
  return typeof x === "number" && Number.isFinite(x);
}

function group(n, decimals) {
  const fixed = Math.abs(n).toFixed(decimals);
  const [whole, frac] = fixed.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return frac ? grouped + "." + frac : grouped;
}

function signOf(n, signed) {
  if (n < 0) return MINUS;
  return signed && n > 0 ? "+" : "";
}

// "£1,052.99"; signed gives "+£52.99" or "−£7.33". Missing gives an en dash.
export function fmtMoney(value, signed = false) {
  if (!isNum(value)) return DASH;
  const rounded = Math.round(value * 100) / 100;
  return signOf(rounded, signed) + "\u00a3" + group(rounded, 2);
}

export function fmtPounds(value) {
  if (!isNum(value)) return DASH;
  const rounded = Math.round(value);
  return signOf(rounded, false) + "\u00a3" + group(rounded, 0);
}

// Fractions in, percent out: 0.0207 -> "+2.07%".
export function fmtPct(fraction, signed = false, decimals = 2) {
  if (!isNum(fraction)) return DASH;
  const pct = Number((fraction * 100).toFixed(decimals));
  return signOf(pct, signed) + Math.abs(pct).toFixed(decimals) + "%";
}

export function fmtTimes(value, decimals = 2) {
  if (!isNum(value)) return DASH;
  return signOf(value, false) + Math.abs(value).toFixed(decimals) + "\u00d7";
}

export function fmtUnits(value) {
  if (!isNum(value)) return DASH;
  return group(value, 4);
}

export function fmtCap(gbp) {
  if (!isNum(gbp)) return DASH;
  if (gbp >= 1e12) return "\u00a3" + (gbp / 1e12).toFixed(2) + "tn";
  if (gbp >= 1e9) return "\u00a3" + (gbp / 1e9).toFixed(1) + "bn";
  return "\u00a3" + Math.round(gbp / 1e6) + "m";
}

function trimZeros(text) {
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

// GBp prices as "12,345p"; other currencies through Intl, falling back to "123.45 XYZ".
export function fmtPrice(price, currency) {
  if (!isNum(price)) return DASH;
  if (currency === "GBp" || currency === "GBX") {
    return signOf(price, false) + trimZeros(group(price, 2)) + "p";
  }
  const code = typeof currency === "string" ? currency : "";
  try {
    return new Intl.NumberFormat("en-GB", { style: "currency", currency: code })
      .format(price).replace(/^-/, MINUS);
  } catch (err) {
    return (signOf(price, false) + group(price, 2) + " " + code).trim();
  }
}

export function fmtScore(score) {
  return isNum(score) ? score.toFixed(1) : DASH;
}

export function fmtPts(score) {
  return isNum(score) ? String(Math.round(score)) : DASH;
}

// ------------------------------------------------------------------------------ dates

export function parseDate(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(text || ""));
  if (!m) return null;
  const ms = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const d = new Date(ms);
  if (d.getUTCMonth() !== Number(m[2]) - 1 || d.getUTCDate() !== Number(m[3])) return null;
  return d;
}

// "31 Dec 2026"
export function fmtDate(text) {
  const d = parseDate(text);
  if (!d) return DASH;
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

// "31 Dec"
export function fmtShortDate(text) {
  const d = parseDate(text);
  if (!d) return DASH;
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

// "Thursday 31 December"
export function fmtLongDay(text) {
  const d = parseDate(text);
  if (!d) return DASH;
  return `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${LONG_MONTHS[d.getUTCMonth()]}`;
}

export function daysBetween(fromText, toMs) {
  const d = parseDate(fromText);
  if (!d || !isNum(toMs)) return null;
  const today = new Date(toMs);
  const utcToday = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate());
  return Math.round((utcToday - d.getTime()) / 86400000);
}

// --------------------------------------------------------------------------- movement

// The small marker beside the position: shape and sign as well as colour.
export function moveMarker(move) {
  const status = move && move.status;
  const delta = move && isNum(move.delta) ? Math.abs(move.delta) : 0;
  if (status === "up") return { text: "\u25b2" + delta, kind: "up", label: "Up " + delta };
  if (status === "down") return { text: "\u25bc" + delta, kind: "down", label: "Down " + delta };
  if (status === "new") return { text: "N", kind: "new", label: "New today" };
  if (status === "same") return { text: DASH, kind: "same", label: "No change" };
  return { text: "", kind: "first", label: "" };
}

// "Up 2, day 6 in the top 10". Nothing for a first run.
export function movementText(move) {
  const marker = moveMarker(move);
  if (!marker.label) return "";
  const days = move.days_in_top10;
  if (!isNum(days)) return marker.label;
  return `${marker.label}, day ${days > 60 ? "60+" : days} in the top 10`;
}

// Points each pillar adds to the score: weight x pillar. They sum to the score.
export function pillarPoints(pillars) {
  const p = pillars || {};
  return ["quality", "value", "momentum"].map((key) => ({
    key,
    weight: WEIGHTS[key],
    score: isNum(p[key]) ? p[key] : null,
    points: isNum(p[key]) ? WEIGHTS[key] * p[key] : null,
  }));
}

// ----------------------------------------------------------------------- plain words

// A company with profit above EBITDA, or a suspicious price jump, is never scored, so those two
// are reasons (below), not flags on a scored company.
const FLAG_TEXT = {
  one_off_cash: "Cash flow looks distorted by a one-off, so cash measures were left out",
  "missing:returns": "Return on equity and assets were missing, so that part scored a neutral 50",
  "missing:op_margin": "Operating margin was missing, so that part scored a neutral 50",
  "missing:cash_conv": "Cash conversion was missing, so that part scored a neutral 50",
  "missing:fcf_yield": "Free cash flow yield was missing, so that part scored a neutral 50",
  "missing:earn_yield": "Earnings yield was missing, so that part scored a neutral 50",
  "missing:ebitda_ev": "EBITDA to enterprise value was missing, so that part scored a neutral 50",
};

export function flagText(flag) {
  return FLAG_TEXT[flag] || "Data note: " + String(flag).replace(/[_:]/g, " ");
}

const REASON_TEXT = {
  small_cap: "worth less than \u00a31bn",
  negative_ebitda: "operating loss (EBITDA at or below zero)",
  negative_fcf: "no free cash flow",
  high_debt: "net debt of three times EBITDA or more",
  no_fundamentals: "accounts not fetched yet",
  old_fundamentals: "accounts data more than 45 days old",
  no_sector: "no sector given",
  no_currency: "currency not stated",
  no_market_cap: "no market value given",
  no_ebitda: "no EBITDA figure",
  no_fcf: "no free cash flow figure",
  no_debt_figure: "no debt figure",
  no_fx: "no exchange rate",
  stale_price: "no recent price",
  price_jump: "price moved too far since the accounts were fetched",
  unit_mismatch: "price and market value do not agree",
  suspect_data: "figures look wrong",
  insufficient_data: "too many measures missing",
  one_off_income: "profit above EBITDA, which points to a one-off gain",
  price_glitch: "a one-day price move of more than threefold",
  data_error: "figures could not be processed",
  duplicate_listing: "second listing of a company already counted",
};

export function reasonText(reason) {
  return REASON_TEXT[reason] || String(reason).replace(/_/g, " ");
}

// The main reasons for not scoring, largest first.
export function topReasons(unscored, limit = 6) {
  return Object.entries(unscored || {})
    .filter(([, n]) => isNum(n) && n > 0)
    .sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))
    .slice(0, limit)
    .map(([reason, count]) => ({ reason, count, text: reasonText(reason) }));
}

export function savedIndices(indices) {
  return Object.entries(indices || {})
    .filter(([, v]) => v && v.source !== "live")
    .map(([name, v]) => ({ name, source: v.source, date: v.date || null }));
}

export function netDebtText(value) {
  if (!isNum(value)) return DASH;
  return value < 0 ? "Net cash" : fmtTimes(value, 1);
}

// ------------------------------------------------------------------------ page state

// Which notices to show above the table. `latest` and `status` are parsed files or null.
export function stateNotices(latest, status, nowMs) {
  const out = [];
  if (!latest) {
    out.push({ kind: "empty", actions: true,
      text: "No results yet. In the repository, open Actions, choose Daily scores, and press " +
        "Run workflow. The first run can take about an hour." });
    if (status && status.ok === false && status.message) {
      out.push({ kind: "warn", text: "Last attempt: " + status.message });
    }
    return out;
  }
  // A published run can carry a message: it names a missing index or exchange rate.
  const why = status && status.ok === true && typeof status.message === "string" &&
    status.last_published === latest.run_date ? status.message.trim() : "";
  if (latest.provisional) {
    const known = status && status.universe && isNum(status.universe.coverage);
    const low = known && status.universe.coverage < PROVISIONAL_BELOW;
    if (low || !why) {
      const cov = known
        ? Math.round(status.universe.coverage * 100) + "% of companies have data so far."
        : "Not all companies have data yet.";
      out.push({ kind: "warn",
        text: `Early results: ${cov} Ranks will shift until this passes 80%.` });
    }
  }
  if (why) out.push({ kind: "warn", text: why });
  if (status && status.ok === false) {
    out.push({ kind: "warn", text: "Today\u2019s update did not finish. Showing results from " +
      fmtDate(status.last_published || latest.run_date) + "." });
  }
  const age = daysBetween(latest.run_date, nowMs);
  if (isNum(age) && age > STALE_AFTER_DAYS) {
    out.push({ kind: "warn", actions: true,
      text: `These results are ${age} days old. Check the Actions page.` });
  }
  return out;
}

// Notices for the portfolio view. `portfolio` is the parsed file or null.
export function portfolioNotices(portfolio) {
  const issues = portfolio && portfolio.issues_status;
  if (issues && issues.ok === false) {
    return [{ kind: "warn", text: "Track and Stop tracking requests could not be read from " +
      "GitHub at the last run. They stay open there and will be tried again." }];
  }
  return [];
}

// ------------------------------------------------------------------- loading and routing

// One answer for a file from the answers of every place it was asked for, in order.
// Each answer is { state: "ok", data } | { state: "missing" } (a 404) | { state: "error" }.
// The first that worked wins. The file is absent only if EVERY source said 404; if any source
// failed for another reason the answer is an error, so the caller keeps what it had.
export function mergeLoads(results) {
  const list = Array.isArray(results) ? results.filter((r) => r && typeof r.state === "string") : [];
  const ok = list.find((r) => r.state === "ok");
  if (ok) return ok;
  if (list.length && list.every((r) => r.state === "missing")) return { state: "missing" };
  return { state: "error" };
}

// What to hold for a file after a load: new data, nothing (it does not exist yet), or, after an
// error, exactly what was held before, flagged so the network notice can be shown.
export function applyLoad(previous, result) {
  const state = result && result.state;
  if (state === "ok") return { data: result.data, seen: true, failed: false };
  if (state === "missing") return { data: null, seen: true, failed: false };
  return { data: previous ? previous.data : null, seen: Boolean(previous && previous.seen),
    failed: true };
}

// The view a location hash names. Anything else (such as "#main" from the skip link, or an
// unknown anchor) keeps the view that is showing; with none yet, the table.
export function viewFromHash(hash, current) {
  const name = String(hash || "").replace(/^#/, "");
  if (VIEWS.includes(name)) return name;
  return VIEWS.includes(current) ? current : "top";
}

// Which folds ("Data coverage", "Closed positions") the reader has opened. A re-render builds
// the fold again, so its state has to live outside the DOM.
export function setFold(folds, key, open) {
  return { ...(folds || {}), [key]: Boolean(open) };
}

export function isFoldOpen(folds, key) {
  return Boolean(folds && folds[key] === true);
}

// --------------------------------------------------------------- pending Track requests

export function cleanPending(list, nowMs) {
  if (!Array.isArray(list)) return [];
  return list.filter((e) => e && typeof e.ticker === "string" &&
    (e.action === "track" || e.action === "untrack") && isNum(e.at) &&
    nowMs - e.at < PENDING_MS && nowMs - e.at >= 0);
}

export function addPending(list, ticker, action, nowMs) {
  const kept = cleanPending(list, nowMs).filter((e) => e.ticker !== ticker);
  kept.push({ ticker, action, at: nowMs });
  return kept;
}

// True while a request is under 30 minutes old and the portfolio does not show it yet.
export function isPending(list, ticker, action, nowMs, openTickers) {
  const open = openTickers instanceof Set ? openTickers : new Set(openTickers || []);
  const entry = cleanPending(list, nowMs).find((e) => e.ticker === ticker && e.action === action);
  if (!entry) return false;
  return action === "track" ? !open.has(ticker) : open.has(ticker);
}

// ------------------------------------------------------------------- all companies

// scores.json rows -> objects. Bad rows are dropped.
export function scoreRows(scores) {
  if (!scores || !Array.isArray(scores.rows)) return [];
  const cols = Array.isArray(scores.columns) ? scores.columns : [];
  const at = (name) => cols.indexOf(name);
  const idx = { rank: at("rank"), ticker: at("ticker"), name: at("name"), region: at("region"),
    sector: at("sector"), score: at("score"), quality: at("quality"), value: at("value"),
    momentum: at("momentum") };
  if (idx.rank < 0 || idx.ticker < 0 || idx.score < 0) return [];
  return scores.rows.filter((r) => Array.isArray(r) && typeof r[idx.ticker] === "string")
    .map((r) => ({
      rank: r[idx.rank], ticker: r[idx.ticker],
      name: typeof r[idx.name] === "string" ? r[idx.name] : r[idx.ticker],
      region: r[idx.region] || "", sector: r[idx.sector] || "", score: r[idx.score],
      pillars: { quality: r[idx.quality], value: r[idx.value], momentum: r[idx.momentum] },
    }));
}

export function filterScores(rows, query) {
  const q = String(query || "").trim().toLowerCase();
  if (!q) return rows;
  return rows.filter((r) => r.ticker.toLowerCase().includes(q) ||
    r.name.toLowerCase().includes(q));
}

// ------------------------------------------------------------------------------ chart

function rangeStart(lastDate, range) {
  const d = parseDate(lastDate);
  if (!d || range === "all") return null;
  const months = range === "1m" ? 1 : 3;
  const monthEnd = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - months + 1, 0));
  const day = Math.min(d.getUTCDate(), monthEnd.getUTCDate());      // 31 Dec -> 30 Sep
  return new Date(Date.UTC(monthEnd.getUTCFullYear(), monthEnd.getUTCMonth(), day))
    .toISOString().slice(0, 10);
}

function round1(n) {
  return Math.round(n * 10) / 10;
}

// Geometry for the paper-value chart. rows: [date, total_value, contributed, open_count].
// kind is "empty" (nothing), "single" (one dot) or "line".
export function chartModel(rows, range = "all", size = {}) {
  const width = size.width || 390;
  const height = size.height || 190;
  // Left gutter for the pound labels, right gutter for the two end labels.
  const pad = { left: 50, right: 92, top: 14, bottom: 24 };
  const clean = (Array.isArray(rows) ? rows : [])
    .filter((r) => Array.isArray(r) && parseDate(r[0]) && isNum(r[1]) && isNum(r[2]))
    .map((r) => ({ date: r[0], value: r[1], put: r[2] }))
    .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  const base = { width, height, pad, range, points: [], valuePath: "", putPath: "", yTicks: [],
    xLabels: [], endLabels: [], summary: "No paper value history yet.", kind: "empty", note: "" };
  if (!clean.length) return base;

  const start = rangeStart(clean[clean.length - 1].date, range);
  const shown = start ? clean.filter((p) => p.date >= start) : clean;
  const values = shown.flatMap((p) => [p.value, p.put]);
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  if (hi - lo < 10) {                       // minimum range of £10, centred
    const mid = (hi + lo) / 2;
    lo = mid - 5;
    hi = mid + 5;
  }
  const margin = (hi - lo) * 0.05;          // 5% padding; the axis need not start at zero
  lo -= margin;
  hi += margin;

  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const t0 = parseDate(shown[0].date).getTime();
  const t1 = parseDate(shown[shown.length - 1].date).getTime();
  const xOf = (date) => (t1 === t0 ? pad.left + innerW / 2
    : pad.left + innerW * (parseDate(date).getTime() - t0) / (t1 - t0));
  const yOf = (v) => pad.top + innerH * (1 - (v - lo) / (hi - lo));

  const points = shown.map((p) => ({ ...p, x: round1(xOf(p.date)), y: round1(yOf(p.value)),
    putY: round1(yOf(p.put)) }));
  const first = points[0];
  const last = points[points.length - 1];
  const yTicks = [lo + margin, (lo + hi) / 2, hi - margin].map((v) => ({
    value: v, y: round1(yOf(v)), label: fmtPounds(v) }));
  const single = points.length === 1;
  const valuePath = single ? "" : points.map((p, i) => `${i ? "L" : "M"}${p.x} ${p.y}`).join(" ");
  // Step line: the amount put in changes on the day a position is opened.
  const putPath = single ? "" : points.map((p, i) =>
    (i ? `H${p.x} V${p.putY}` : `M${p.x} ${p.putY}`)).join(" ");
  const change = last.value - last.put;
  const summary = single
    ? `Paper value ${fmtMoney(last.value)} on ${fmtDate(last.date)}, with ${fmtMoney(last.put)} put in.`
    : `Line chart of total paper value from ${fmtDate(first.date)} to ${fmtDate(last.date)}. ` +
      `It went from ${fmtMoney(first.value)} to ${fmtMoney(last.value)}. ` +
      `${fmtMoney(last.put)} has been put in, a ${change < 0 ? "loss" : "gain"} of ` +
      `${fmtMoney(Math.abs(change))}.`;
  // Direct labels at the right-hand end, kept at least 14 units apart.
  let valueLabelY = last.y;
  let putLabelY = last.putY;
  if (Math.abs(valueLabelY - putLabelY) < 14) {
    const mid = (valueLabelY + putLabelY) / 2;
    const valueOnTop = last.value >= last.put;
    valueLabelY = mid + (valueOnTop ? -7 : 7);
    putLabelY = mid + (valueOnTop ? 7 : -7);
  }
  const endLabels = [
    { key: "value", x: width - pad.right + 10, y: round1(valueLabelY), text: "Value " + fmtPounds(last.value) },
    { key: "put", x: width - pad.right + 10, y: round1(putLabelY), text: "Put in " + fmtPounds(last.put) },
  ];
  return { ...base, kind: single ? "single" : "line", points, valuePath, putPath, yTicks, endLabels,
    xLabels: single ? [fmtShortDate(first.date)] : [fmtShortDate(first.date), fmtShortDate(last.date)],
    lo, hi, summary, note: single ? "The chart starts building tomorrow" : "" };
}

// Index of the point nearest to an x position (for tap and drag).
export function nearestPoint(points, x) {
  if (!Array.isArray(points) || !points.length) return -1;
  let best = 0;
  for (let i = 1; i < points.length; i += 1) {
    if (Math.abs(points[i].x - x) < Math.abs(points[best].x - x)) best = i;
  }
  return best;
}

// Direction words and arrow for a profit or loss: never colour alone.
export function plMarker(value) {
  if (!isNum(value) || Math.round(value * 100) === 0) return { arrow: DASH, kind: "flat", word: "No change" };
  return value > 0 ? { arrow: "\u25b2", kind: "up", word: "Profit" }
    : { arrow: "\u25bc", kind: "down", word: "Loss" };
}
