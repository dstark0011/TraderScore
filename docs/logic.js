// PURE helpers: formatting, URLs, state text, chart geometry and the paper-portfolio accounting.
// No DOM, no fetch, no storage, no clock: the time is always passed in.

export const DEFAULT_OWNER = "dstark0011";
export const DEFAULT_REPO = "TraderScore";
export const BRANCH = "main";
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
    : `Line chart of total paper value on the ${points.length} days recorded from ` +
      `${fmtDate(first.date)} to ${fmtDate(last.date)}. It went from ${fmtMoney(first.value)} to ${fmtMoney(last.value)}. ` +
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
    lo, hi, summary,
    note: single ? "One day recorded so far. The line grows on the days you open the app." : "" };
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

// ====================================================================================
// Paper portfolio. Simulated money only. It lives in this browser and nowhere else.
//
//   p  = price / unit divisor (pounds, not pence)
//   fx = pounds per one major unit of the trading currency
//
// Money is counted in whole pence, so every figure on screen adds up exactly.
// ====================================================================================

export const STAKE_GBP = 500;
export const DOC_SCHEMA = 1;
export const DOC_APP = "traderscore";
export const MAX_DATA_AGE_DAYS = 10;          // no new position on prices older than this
export const LONG_SILENCE_DAYS = 30;          // "may be suspended or delisted"
export const BACKUP_EVERY_DAYS = 7;
export const MAX_OPEN = 500;
export const MAX_CLOSED = 5000;
export const MAX_HISTORY = 5000;
export const MAX_IMPORT_BYTES = 2000000;
export const TICKER_RE =
  /^[A-Z0-9][A-Z0-9-]{0,11}(\.(L|IR|PA|AS|BR|LS|MI|MC|DE|SW|ST|CO|HE|OL|WA|VI|AT|T|HK|SI|AX))?$/;

const STAKE_PENCE = STAKE_GBP * 100;
const PRICE_STATES = ["ok", "stale", "suspect", "no_price", "no_fx"];
const STAMP_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$/;
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,59}$/;
const CCY_RE = /^[A-Za-z]{3}$/;
const MAJOR_RE = /^[A-Z]{3}$/;
const FORBIDDEN_KEYS = ["__proto__", "constructor", "prototype"];

function isObj(x) {
  return x !== null && typeof x === "object" && !Array.isArray(x);
}

function own(obj, key) {
  return Object.prototype.hasOwnProperty.call(obj, key) ? obj[key] : undefined;
}

function inRange(x, low, high) {
  return isNum(x) && x > low && x <= high;
}

function isDay(text) {
  if (typeof text !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(text)) return false;
  const d = parseDate(text);
  return Boolean(d) && d.getUTCFullYear() >= 2000 && d.getUTCFullYear() <= 2200;
}

function isStamp(text) {
  return typeof text === "string" && STAMP_RE.test(text) && isDay(text.slice(0, 10)) &&
    Number.isFinite(Date.parse(text));
}

function stamp(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function round8(x) {
  return Math.round(x * 1e8) / 1e8;
}

function maxDay(...days) {
  return days.filter(isDay).sort().pop() || null;
}

// ------------------------------------------------------------------ the published prices

// quotes.json -> lookups. Null if the file is not usable. Nothing in it is trusted: every
// row, rate and split is checked, and bad ones are left out.
export function quoteBook(file) {
  if (!isObj(file) || file.schema !== 1 || !Array.isArray(file.rows) || !isDay(file.run_date)) {
    return null;
  }
  const cols = Array.isArray(file.columns) ? file.columns : [];
  const at = {};
  for (const name of ["ticker", "name", "currency", "close", "date", "flag"]) {
    at[name] = cols.indexOf(name);
    if (at[name] < 0) return null;
  }
  const rows = new Map();
  for (const r of file.rows) {
    if (!Array.isArray(r)) continue;
    const ticker = r[at.ticker];
    const flag = r[at.flag];
    if (typeof ticker !== "string" || !TICKER_RE.test(ticker)) continue;
    if (!inRange(r[at.close], 0, 1e9) || !isDay(r[at.date])) continue;
    if (typeof r[at.currency] !== "string" || !CCY_RE.test(r[at.currency])) continue;
    rows.set(ticker, {
      ticker,
      name: typeof r[at.name] === "string" && r[at.name] ? r[at.name].slice(0, 200) : ticker,
      currency: r[at.currency], close: r[at.close], date: r[at.date],
      // An unknown flag is treated as the cautious one.
      flag: flag === "" ? "" : flag === "stale" ? "stale" : "suspect",
    });
  }
  const fx = new Map([["GBP", { rate: 1, date: null }]]);
  for (const [ccy, item] of Object.entries(isObj(file.fx) ? file.fx : {})) {
    if (MAJOR_RE.test(ccy) && ccy !== "GBP" && Array.isArray(item) && inRange(item[0], 0, 1e4)) {
      fx.set(ccy, { rate: item[0], date: isDay(item[1]) ? item[1] : null });
    }
  }
  const units = new Map();
  for (const [ccy, item] of Object.entries(isObj(file.minor_units) ? file.minor_units : {})) {
    if (CCY_RE.test(ccy) && Array.isArray(item) && MAJOR_RE.test(String(item[0])) &&
        (item[1] === 100 || item[1] === 1)) {
      units.set(ccy, { major: item[0], divisor: item[1] });
    }
  }
  const splits = new Map();
  for (const [ticker, list] of Object.entries(isObj(file.splits) ? file.splits : {})) {
    if (!TICKER_RE.test(ticker) || !Array.isArray(list)) continue;
    const events = list
      .filter((e) => Array.isArray(e) && isDay(e[0]) && inRange(e[1], 0, 10000) && e[1] !== 1 &&
        e[1] >= 0.0001)
      .map((e) => ({ date: e[0], ratio: e[1] }))
      .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
    if (events.length) splits.set(ticker, events);
  }
  return { runDate: file.run_date, rows, fx, units, splits,
    splitsFrom: isDay(file.splits_from) ? file.splits_from : null };
}

// Pence against pounds comes from the published table: "GBp" -> { major: "GBP", divisor: 100 }.
// A currency that is not in the table and is not a plain three-capital code is not guessed at.
function unitOf(book, currency) {
  const found = book && book.units.get(currency);
  if (found) return { ...found };
  return MAJOR_RE.test(String(currency)) ? { major: currency, divisor: 1 } : null;
}

// The published price of one company and whether it can be used.
// state: "ok" | "no_price" (not in the file) | "stale" | "suspect" | "no_fx".
export function priceOf(book, ticker) {
  const row = book ? book.rows.get(ticker) : null;
  if (!row) return { state: "no_price" };
  const unit = unitOf(book, row.currency);
  const rate = unit ? book.fx.get(unit.major) : null;
  const base = { row, major: unit ? unit.major : null, divisor: unit ? unit.divisor : null,
    fx: rate ? rate.rate : null };
  if (row.flag) return { ...base, state: row.flag };
  if (!rate) return { ...base, state: "no_fx" };
  return { ...base, state: "ok" };
}

// A prices file older than the one this portfolio was last valued with must not be used: it
// may show prices from before a split that has already been applied. (The Pages copy can lag
// behind raw.githubusercontent.com.)
export function usableBook(doc, book) {
  if (!book) return null;
  if (doc && isDay(doc.data_date) && book.runDate < doc.data_date) return null;
  return book;
}

// --------------------------------------------------------------------------- the document

export function emptyDoc(id, nowMs) {
  return { app: DOC_APP, schema: DOC_SCHEMA, id: String(id), rev: 0, updated_at: stamp(nowMs),
    data_date: null, open: [], closed: [], history: [] };
}

export function isEmptyDoc(doc) {
  return !doc || (doc.open.length === 0 && doc.closed.length === 0);
}

function copyDoc(doc) {
  return JSON.parse(JSON.stringify(doc));
}

function hasForbiddenKey(value, depth = 0) {
  if (value === null || typeof value !== "object") return false;
  if (depth > 12) return true;
  if (Array.isArray(value)) return value.some((item) => hasForbiddenKey(item, depth + 1));
  return Object.keys(value).some((key) => FORBIDDEN_KEYS.includes(key) ||
    hasForbiddenKey(value[key], depth + 1));
}

function cleanSplits(list) {
  if (!Array.isArray(list) || list.length > 100) return null;
  const out = [];
  for (const e of list) {
    if (!isObj(e) || !isDay(own(e, "date")) || !inRange(own(e, "ratio"), 0, 10000)) return null;
    out.push({ date: e.date, ratio: e.ratio });
  }
  return out;
}

function cleanPosition(raw, closed) {
  if (!isObj(raw)) return null;
  const g = (key) => own(raw, key);
  const text = (key, re) => typeof g(key) === "string" && re.test(g(key));
  if (!text("id", ID_RE) || !text("ticker", TICKER_RE) || !text("currency", CCY_RE) ||
      !text("major", MAJOR_RE)) return null;
  if (typeof g("name") !== "string" || !g("name") || g("name").length > 200) return null;
  if (g("divisor") !== 1 && g("divisor") !== 100) return null;
  if (g("cost_gbp") !== STAKE_GBP) return null;
  if (!isStamp(g("opened_at")) || !isDay(g("entry_price_date")) || !isDay(g("splits_through"))) {
    return null;
  }
  if (!inRange(g("entry_price"), 0, 1e9) || !inRange(g("entry_fx"), 0, 1e4) ||
      !inRange(g("units"), 0, 1e12)) return null;
  const splits = cleanSplits(g("splits"));
  if (!splits) return null;
  const pos = { id: g("id"), ticker: g("ticker"), name: g("name"), currency: g("currency"),
    major: g("major"), divisor: g("divisor"), opened_at: g("opened_at"),
    entry_price: g("entry_price"), entry_price_date: g("entry_price_date"),
    entry_fx: g("entry_fx"), units: g("units"), cost_gbp: STAKE_GBP };
  if (closed) {
    if (!isStamp(g("closed_at")) || !isDay(g("exit_price_date")) ||
        !inRange(g("exit_price"), 0, 1e9) || !inRange(g("exit_fx"), 0, 1e4) ||
        typeof g("used_mark") !== "boolean") return null;
    Object.assign(pos, { closed_at: g("closed_at"), exit_price: g("exit_price"),
      exit_price_date: g("exit_price_date"), exit_fx: g("exit_fx"), used_mark: g("used_mark") });
  } else {
    if (!isDay(g("price_date")) || !inRange(g("price"), 0, 1e9) || !inRange(g("fx"), 0, 1e4) ||
        !PRICE_STATES.includes(g("price_state"))) return null;
    Object.assign(pos, { price: g("price"), price_date: g("price_date"), fx: g("fx"),
      price_state: g("price_state") });
  }
  pos.splits_through = g("splits_through");
  pos.splits = splits;
  pos.split_gap = g("split_gap") === true;
  return pos;
}

// Changes a document written by an older version into the current shape, one step at a time.
// There is only one version so far, so the table is empty; the next version adds
// `1: (doc) => ({ ...doc, schema: 2, ... })`.
const MIGRATIONS = {};

export function migrateDoc(raw) {
  let doc = raw;
  for (let guard = 0; guard < 20 && isObj(doc) && Number.isInteger(doc.schema) &&
      doc.schema < DOC_SCHEMA; guard += 1) {
    const step = MIGRATIONS[doc.schema];
    if (typeof step !== "function") return null;
    doc = step(doc);
  }
  return doc;
}

// Never trust a stored, imported or restored document. This returns a new object that holds
// only the known fields, each one checked, or says what is wrong. One damaged position makes
// the whole document invalid: quietly dropping part of the owner's record would be worse.
export function validateDoc(input) {
  const bad = (error) => ({ ok: false, error });
  if (!isObj(input)) return bad("This is not a TraderScore portfolio.");
  if (hasForbiddenKey(input)) return bad("The portfolio holds names that are not allowed.");
  if (own(input, "app") !== DOC_APP || !Number.isInteger(own(input, "schema")) ||
      input.schema < 1) return bad("This is not a TraderScore portfolio.");
  if (input.schema > DOC_SCHEMA) {
    return bad("This portfolio was saved by a newer version of TraderScore.");
  }
  const raw = migrateDoc(input);
  if (!isObj(raw) || raw.schema !== DOC_SCHEMA) {
    return bad("This portfolio was saved by a version that can no longer be read.");
  }
  const g = (key) => own(raw, key);
  if (typeof g("id") !== "string" || !ID_RE.test(g("id"))) return bad("The portfolio has no valid identity.");
  if (!Number.isInteger(g("rev")) || g("rev") < 0 || g("rev") > 1e9 || !isStamp(g("updated_at"))) {
    return bad("The portfolio's change record is damaged.");
  }
  if (g("data_date") !== null && !isDay(g("data_date"))) return bad("The portfolio's data date is damaged.");
  if (!Array.isArray(g("open")) || !Array.isArray(g("closed")) || !Array.isArray(g("history"))) {
    return bad("The portfolio's lists are missing.");
  }
  if (g("open").length > MAX_OPEN || g("closed").length > MAX_CLOSED ||
      g("history").length > MAX_HISTORY) return bad("The portfolio is larger than this app allows.");
  const doc = { app: DOC_APP, schema: DOC_SCHEMA, id: g("id"), rev: g("rev"),
    updated_at: g("updated_at"), data_date: g("data_date"), open: [], closed: [], history: [] };
  const ids = new Set();
  const tickers = new Set();
  for (const [list, closed] of [[g("open"), false], [g("closed"), true]]) {
    for (const item of list) {
      const pos = cleanPosition(item, closed);
      if (!pos) return bad("A position in the portfolio is damaged.");
      if (ids.has(pos.id)) return bad("Two positions in the portfolio share an identity.");
      ids.add(pos.id);
      if (!closed) {
        if (tickers.has(pos.ticker)) return bad("A company is listed as open twice.");
        tickers.add(pos.ticker);
      }
      (closed ? doc.closed : doc.open).push(pos);
    }
  }
  const days = new Map();
  for (const row of g("history")) {
    if (!Array.isArray(row) || !isDay(row[0]) || !isNum(row[1]) || row[1] < 0 || row[1] > 1e9 ||
        !isNum(row[2]) || row[2] < 0 || row[2] > 1e9 || !Number.isInteger(row[3]) || row[3] < 0 ||
        row[3] > MAX_OPEN) return bad("The value history is damaged.");
    days.set(row[0], [row[0], row[1], row[2], row[3]]);
  }
  doc.history = [...days.values()].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  return { ok: true, doc };
}

// Text -> validated document. Used for the stored copy, an imported file and a restored backup.
export function parseDoc(text) {
  if (typeof text !== "string" || text.length > MAX_IMPORT_BYTES) {
    return { ok: false, error: "The file is too large to be a TraderScore portfolio." };
  }
  let raw;
  try {
    raw = JSON.parse(text);
  } catch (err) {
    return { ok: false, error: "The file is not valid JSON." };
  }
  return validateDoc(raw);
}

// The text that is stored, exported and backed up. It is built from a validated copy, so it
// can only ever hold the portfolio's own fields: nothing else, and never the backup token.
export function serialiseDoc(doc, pretty = false) {
  const checked = validateDoc(doc);
  if (!checked.ok) throw new Error(checked.error);
  return JSON.stringify(checked.doc, null, pretty ? 1 : undefined);
}

// What a document holds, for the question asked before it replaces the one on the phone.
export function describeDoc(doc) {
  const opened = [...doc.open, ...doc.closed].map((p) => p.opened_at).sort();
  return { open: doc.open.length, closed: doc.closed.length,
    first: opened.length ? opened[0].slice(0, 10) : null, changed: doc.updated_at.slice(0, 10),
    put_in: STAKE_GBP * (doc.open.length + doc.closed.length),
    tickers: doc.open.map((p) => p.ticker) };
}

export function describeText(info) {
  const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  if (!info.open && !info.closed) return "no positions";
  return `${count(info.open, "open position")} and ${count(info.closed, "closed position")}, ` +
    `first tracked ${fmtDate(info.first)}, last changed ${fmtDate(info.changed)}`;
}

// ------------------------------------------------------------------------------ accounting

function valuePence(units, price, divisor, fx) {
  return Math.round(units * (price / divisor) * fx * 100);
}

// Displayed figures for one position, all derived from whole pence:
//   profit = value - cost;  share-price effect = 500 x (p / p_entry - 1), rounded;
//   currency effect = profit - share-price effect (it holds the small cross term and at most
//   half a penny of rounding). So the two effects always sum exactly to the profit.
export function positionFigures(pos) {
  const closed = typeof pos.closed_at === "string";
  const price = closed ? pos.exit_price : pos.price;
  const fx = closed ? pos.exit_fx : pos.fx;
  const value = valuePence(pos.units, price, pos.divisor, fx);
  const pnl = value - STAKE_PENCE;
  const priceEffect = Math.round(STAKE_PENCE * (price / pos.entry_price - 1));
  const out = { pnl_gbp: pnl / 100, pnl_pct: Math.round(pnl / STAKE_PENCE * 10000) / 10000,
    price_effect_gbp: priceEffect / 100, fx_effect_gbp: (pnl - priceEffect) / 100 };
  out[closed ? "proceeds_gbp" : "value_gbp"] = value / 100;
  return out;
}

// Totals are sums of the position figures, in pence, so the summary is exactly the sum of the
// rows: total = open value + closed proceeds; profit = total - put in = open + closed profit.
export function summarise(doc) {
  const open = doc.open.map((p) => ({ ...p, ...positionFigures(p) }));
  const closed = doc.closed.map((p) => ({ ...p, ...positionFigures(p) }));
  const pence = (list, key) => list.reduce((sum, p) => sum + Math.round(p[key] * 100), 0);
  const openValue = pence(open, "value_gbp");
  const proceeds = pence(closed, "proceeds_gbp");
  const openCost = open.length * STAKE_PENCE;
  const closedCost = closed.length * STAKE_PENCE;
  const contributed = openCost + closedCost;
  const pnl = openValue + proceeds - contributed;
  return { open, closed, summary: {
    open_count: open.length, closed_count: closed.length, contributed: contributed / 100,
    open_value: openValue / 100, closed_proceeds: proceeds / 100,
    total_value: (openValue + proceeds) / 100, pnl: pnl / 100,
    pnl_pct: contributed > 0 ? Math.round(pnl / contributed * 10000) / 10000 : null,
    realised: (proceeds - closedCost) / 100, unrealised: (openValue - openCost) / 100 } };
}

// The published closes are already restated for splits, so units and prices held from before
// a split must follow. Each event is applied once: only if it is dated after `splits_through`
// and is not already in the position's own list. Value is unchanged by the split itself.
function applySplits(pos, book) {
  let changed = false;
  if (book.splitsFrom && pos.splits_through < book.splitsFrom && !pos.split_gap) {
    pos.split_gap = true;               // the published list no longer reaches back far enough
    changed = true;
  }
  const events = book.splits.get(pos.ticker) || [];
  for (const event of events) {
    if (event.date <= pos.splits_through) continue;
    if (pos.splits.some((s) => s.date === event.date)) continue;
    pos.units = round8(pos.units * event.ratio);
    pos.entry_price /= event.ratio;
    pos.price /= event.ratio;
    pos.splits.push({ date: event.date, ratio: event.ratio });
    changed = true;
  }
  const row = book.rows.get(pos.ticker);
  const through = maxDay(pos.splits_through, book.runDate, row && row.date,
    events.length ? events[events.length - 1].date : null);
  if (through !== pos.splits_through) {
    pos.splits_through = through;
    changed = true;
  }
  return changed;
}

function uniqueId(doc, ticker, nowMs) {
  const taken = new Set([...doc.open, ...doc.closed].map((p) => p.id));
  let id = `${ticker}-${Math.floor(nowMs)}`;
  for (let n = 2; taken.has(id); n += 1) id = `${ticker}-${Math.floor(nowMs)}-${n}`;
  return id;
}

function touch(doc, nowMs) {
  doc.rev += 1;
  doc.updated_at = stamp(nowMs);
}

// Open a simulated £500 position at the latest published close. Returns a new document, or
// the reason nothing was opened: "duplicate", "full", "no_data", "old_data", "no_price",
// "stale", "suspect" or "no_fx".
export function trackPosition(doc, book, ticker, nowMs) {
  const fail = (reason) => ({ ok: false, reason });
  if (doc.open.some((p) => p.ticker === ticker)) return fail("duplicate");
  if (doc.open.length >= MAX_OPEN || doc.closed.length + doc.open.length >= MAX_CLOSED) {
    return fail("full");
  }
  book = usableBook(doc, book);
  if (!book) return fail("no_data");
  const age = daysBetween(book.runDate, nowMs);
  if (!isNum(age) || age > MAX_DATA_AGE_DAYS) return fail("old_data");
  const quote = priceOf(book, ticker);
  if (quote.state !== "ok") return fail(quote.state);
  const next = copyDoc(doc);
  const events = book.splits.get(ticker) || [];
  const row = quote.row;
  const pos = {
    id: uniqueId(doc, ticker, nowMs), ticker, name: row.name, currency: row.currency,
    major: quote.major, divisor: quote.divisor, opened_at: stamp(nowMs),
    entry_price: row.close, entry_price_date: row.date, entry_fx: quote.fx,
    units: round8(STAKE_GBP / (row.close / quote.divisor * quote.fx)), cost_gbp: STAKE_GBP,
    price: row.close, price_date: row.date, fx: quote.fx, price_state: "ok",
    // The close is already restated for every split in this file, so none of them applies.
    splits_through: maxDay(book.runDate, row.date,
      events.length ? events[events.length - 1].date : null),
    splits: [], split_gap: false,
  };
  if (!inRange(pos.units, 0, 1e12)) return fail("no_price");
  next.open.push(pos);
  next.data_date = maxDay(next.data_date, book.runDate);
  touch(next, nowMs);
  return { ok: true, doc: next, position: pos };
}

// Mark every open position to the published closes. A position never closes by itself.
// A company with no usable price keeps its last value and says why in `price_state`.
export function revalueDoc(doc, book) {
  book = usableBook(doc, book);
  if (!book) return { doc, changed: false };
  const next = copyDoc(doc);
  let changed = false;
  for (const pos of next.open) {
    if (applySplits(pos, book)) changed = true;
    const quote = priceOf(book, pos.ticker);
    // A change of quote currency cannot be valued against the entry price.
    const state = quote.state === "ok" && quote.row.currency !== pos.currency
      ? "no_price" : quote.state;
    if (state === "ok" && quote.row.date >= pos.price_date) {
      if (pos.price !== quote.row.close || pos.price_date !== quote.row.date ||
          pos.fx !== quote.fx) changed = true;
      pos.price = quote.row.close;
      pos.price_date = quote.row.date;
      pos.fx = quote.fx;
    }
    if (pos.price_state !== state) {
      pos.price_state = state;
      changed = true;
    }
  }
  if (next.data_date !== book.runDate) {
    next.data_date = book.runDate;
    changed = true;
  }
  return changed ? { doc: next, changed: true } : { doc, changed: false };
}

// Close a position at the latest published close, or at its last stored value when there is
// no usable price today (`usedMark`). The realised result stays in the totals.
export function untrackPosition(doc, book, id, nowMs) {
  const index = doc.open.findIndex((p) => p.id === id);
  if (index < 0) return { ok: false, reason: "not_open" };
  book = usableBook(doc, book);
  const next = copyDoc(doc);
  const pos = next.open[index];
  let exit = { price: pos.price, date: pos.price_date, fx: pos.fx };
  let usedMark = true;
  if (book) {
    applySplits(pos, book);
    exit.price = pos.price;
    const quote = priceOf(book, pos.ticker);
    if (quote.state === "ok" && quote.row.currency === pos.currency &&
        quote.row.date >= pos.price_date) {
      exit = { price: quote.row.close, date: quote.row.date, fx: quote.fx };
      usedMark = false;
    }
    next.data_date = maxDay(next.data_date, book.runDate);
  }
  const closed = { id: pos.id, ticker: pos.ticker, name: pos.name, currency: pos.currency,
    major: pos.major, divisor: pos.divisor, opened_at: pos.opened_at,
    entry_price: pos.entry_price, entry_price_date: pos.entry_price_date, entry_fx: pos.entry_fx,
    units: pos.units, cost_gbp: STAKE_GBP, closed_at: stamp(nowMs), exit_price: exit.price,
    exit_price_date: exit.date, exit_fx: exit.fx, used_mark: usedMark,
    splits_through: pos.splits_through, splits: pos.splits, split_gap: pos.split_gap };
  next.open.splice(index, 1);
  next.closed.push(closed);
  touch(next, nowMs);
  return { ok: true, doc: next, closed: { ...closed, ...positionFigures(closed) }, usedMark };
}

// One point of total paper value per published data date. Without `replace` a date that
// already has a point is left alone, so opening the app twice in a day adds one point and a
// day on which the app is not opened has none. Track and Stop tracking pass `replace`, so
// the point for that date shows the portfolio after the change.
export function recordPoint(doc, dataDate, replace = false) {
  if (!isDay(dataDate)) return { doc, changed: false };
  const s = summarise(doc).summary;
  if (s.contributed <= 0) return { doc, changed: false };
  const row = [dataDate, s.total_value, s.contributed, s.open_count];
  const at = doc.history.findIndex((r) => r[0] === dataDate);
  if (at >= 0 && (!replace || doc.history[at].every((v, i) => v === row[i]))) {
    return { doc, changed: false };
  }
  const next = copyDoc(doc);
  if (at >= 0) next.history[at] = row;
  else next.history.push(row);
  next.history.sort((a, b) => (a[0] < b[0] ? -1 : 1));
  if (next.history.length > MAX_HISTORY) next.history = next.history.slice(-MAX_HISTORY);
  return { doc: next, changed: true };
}

const TRACK_REFUSALS = {
  duplicate: "is already being tracked.",
  full: "cannot be added: the portfolio is full.",
  no_data: "cannot be tracked until the latest prices have loaded. Refresh and try again.",
  old_data: "cannot be tracked: the published prices are more than 10 days old.",
  no_price: "has no published price, so it cannot be tracked today.",
  stale: "has had no new price for more than 10 days, so it cannot be tracked.",
  suspect: "has a latest price that looks wrong (it moved more than threefold in a day). " +
    "Try again after the next daily run.",
  no_fx: "cannot be tracked today: there is no exchange rate for its currency.",
};

export function trackRefusalText(reason, name) {
  return `${name} ${TRACK_REFUSALS[reason] || "could not be tracked."}`;
}

// Why an open position is not showing today's price, in words. Empty when it is.
export function priceStateText(pos, dataDate) {
  const silent = daysBetween(pos.price_date, parseDate(dataDate) ? parseDate(dataDate).getTime() : NaN);
  const long = isNum(silent) && silent > LONG_SILENCE_DAYS
    ? " The shares may be suspended or delisted." : "";
  if (pos.price_state === "no_price") {
    return "No price was published for this company, perhaps because it has left the lists. " +
      "The last value is kept." + long;
  }
  if (pos.price_state === "stale") {
    return "There has been no new price for more than 10 days. The last value is kept." + long;
  }
  if (pos.price_state === "suspect") {
    return "The newest price moved more than threefold in a day, so it is not being used. " +
      "The earlier value is shown.";
  }
  if (pos.price_state === "no_fx") {
    return "No exchange rate was published for its currency. The last value is kept.";
  }
  return "";
}

// ---------------------------------------------------------------------------------- backup

export const BACKUP_SCHEMA = 1;
const REPO_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\/[A-Za-z0-9._-]{1,100}$/;
const TOKEN_RE = /^[A-Za-z0-9_]{20,255}$/;

// "owner/name" -> { owner, name }, or null. Strict, because both parts go into a URL path.
export function parseRepo(text) {
  const value = String(text == null ? "" : text).trim();
  if (!REPO_RE.test(value)) return null;
  const [owner, name] = value.split("/");
  if (name === "." || name === ".." || owner.endsWith("-")) return null;
  return { owner, name };
}

// A GitHub token is letters, digits and underscores. Anything else (spaces, line breaks,
// quotes) is refused, so nothing odd can reach a request header.
export function isTokenShaped(text) {
  return typeof text === "string" && TOKEN_RE.test(text);
}

// The backup settings held on the phone: { repo, token, last_success, last_attempt, last_result }.
export function cleanBackupSettings(raw) {
  if (!isObj(raw) || own(raw, "schema") !== BACKUP_SCHEMA) return null;
  const repo = parseRepo(own(raw, "repo"));
  if (!repo || !isTokenShaped(own(raw, "token"))) return null;
  const when = (key) => (isStamp(own(raw, key)) ? raw[key] : null);
  const result = own(raw, "last_result");
  return { schema: BACKUP_SCHEMA, repo: `${repo.owner}/${repo.name}`, token: raw.token,
    last_success: when("last_success"), last_attempt: when("last_attempt"),
    last_result: typeof result === "string" && /^[a-z_]{1,20}$/.test(result) ? result : null };
}

// "Weekly": a page cannot run on a schedule, so a backup is due when the app is opened and
// the last one that worked is 7 or more days old, or there has never been one. A last backup
// dated in the future means the clock has been moved back; back up again rather than wait.
export function backupDue(settings, nowMs) {
  if (!settings || !settings.token || !settings.repo || !isNum(nowMs)) return false;
  if (!settings.last_success) return true;
  const last = Date.parse(settings.last_success);
  if (!Number.isFinite(last) || last > nowMs) return true;
  return nowMs - last >= BACKUP_EVERY_DAYS * 86400000;
}

const BACKUP_TEXT = {
  ok: "Backed up.",
  bad_token: "GitHub did not accept the token. It may be mistyped, expired or revoked.",
  no_access: "The token cannot reach that repo. Check the repo name, and that the token " +
    "covers it with Contents set to read and write.",
  read_only: "The token can read that repo but not write to it. Set Contents to read and write.",
  public: "That repo is public, so anyone could read the backup. The backup repo must be " +
    "private. Nothing was sent.",
  conflict: "The backup file changed on GitHub while it was being written. Try again.",
  offline: "GitHub could not be reached. Check your connection. Nothing on this phone has changed.",
  rate: "GitHub is limiting requests at the moment. Try again later.",
  server: "GitHub answered with an error. Try again later.",
  missing: "There is no backup file in that repo yet.",
  bad_file: "The backup file in that repo could not be read as a TraderScore portfolio.",
  different: "The backup in that repo is a different portfolio, so it was not replaced. " +
    "Restore it, or use Back up now to replace it with what is on this phone.",
  newer: "The backup in that repo has later changes than this phone, so it was not replaced. " +
    "Restore it, or use Back up now to replace it.",
  empty: "Nothing is tracked on this phone, so the backup in that repo was left alone.",
  bad_repo: "Write the backup repo as owner/name, for example dstark0011/traderscore-backup.",
  bad_form: "That does not look like a GitHub token.",
};

export function backupText(code) {
  return BACKUP_TEXT[code] || "The backup did not work.";
}

// Should what is on the phone replace the backup that is already in the repo? Automatic
// backups never replace a different portfolio, a later one, or a full one with an empty one.
export function backupGuard(local, remote) {
  if (!remote) return "ok";
  if (isEmptyDoc(local) && !isEmptyDoc(remote)) return "empty";
  if (remote.id !== local.id && !isEmptyDoc(remote)) return "different";
  if (remote.id === local.id && remote.rev > local.rev) return "newer";
  return "ok";
}
