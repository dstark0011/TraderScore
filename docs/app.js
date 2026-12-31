// DOM, fetching and storage. All text from data goes in with textContent, never innerHTML.
//
// The paper portfolio is one JSON document in this browser's localStorage. Nothing about it is
// sent anywhere, except to the owner's own private backup repo if a token has been entered.
import * as L from "./logic.js";
import * as B from "./backup.js";

const FILES = { latest: "latest.json", status: "status.json", quotes: "quotes.json",
  scores: "scores.json" };
const TIMEOUT_MS = 8000;
const REFETCH_AFTER_MS = 60000;
const BACKUP_DELAY_MS = 2500;           // after a change, wait this long, then back up once
const SVG_NS = "http://www.w3.org/2000/svg";
const INDEX_NAMES = { sp500: "S&P 500", ftse100: "FTSE 100", ftse250: "FTSE 250",
  stoxx600: "STOXX Europe 600", nikkei225: "Nikkei 225", hsi: "Hang Seng",
  sti: "Straits Times", asx200: "S&P/ASX 200" };
const DOC_KEY = "traderscore.portfolio";
const BACKUP_KEY = "traderscore.backup";
const PROBE_KEY = "traderscore.probe";

const repo = L.repoFromLocation(location.hostname, location.pathname);
const state = {
  data: { latest: null, status: null, quotes: null, scores: null },
  seen: { latest: false, status: false, quotes: false, scores: false },
  failed: false, loading: false, fetchedAt: 0,
  openTop: null, openPosition: null, openClosed: null, range: "all", query: "",
  shown: L.PAGE_SIZE, scoresWanted: false, chartIndex: -1,
  view: L.viewFromHash(location.hash, "top"),
  folds: {},                            // which folds are open; survives re-rendering
  book: null,                           // the published prices, checked (L.quoteBook)
  pf: { status: "empty", doc: null },   // status: ok | empty | corrupt | unavailable
  flash: null,                          // { kind, text }: the result of the last action
  backup: { settings: null, busy: "", message: "", autoTried: false, timer: 0, again: false,
    formRepo: "", formToken: "" },
  fileMessage: "",
};

// ------------------------------------------------------------------------- small helpers

function $(id) {
  return document.getElementById(id);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function button(className, text, onClick) {
  const node = el("button", className, text);
  node.type = "button";
  if (onClick) node.addEventListener("click", onClick);
  return node;
}

function svg(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
  return node;
}

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function external(anchor, href) {
  anchor.href = href;
  anchor.target = "_blank";
  anchor.rel = "noopener";
  return anchor;
}

function newId() {
  const bytes = new Uint8Array(12);
  window.crypto.getRandomValues(bytes);
  return "pf-" + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

// --------------------------------------------------------------------------------- storage
// Every read and write is wrapped: private browsing, a full disk or a blocked site setting
// must end in a plain message, never in a position that was shown but not kept.

function storage() {
  try {
    return window.localStorage || null;
  } catch (err) {
    return null;
  }
}

function storageWorks() {
  try {
    const box = storage();
    if (!box) return false;
    box.setItem(PROBE_KEY, "1");
    box.removeItem(PROBE_KEY);
    return true;
  } catch (err) {
    return false;
  }
}

// The stored portfolio, validated. A stored document that fails validation is left exactly
// as it is (it is never overwritten by a revaluation) and the page says so.
function readDoc() {
  if (!storageWorks()) return { status: "unavailable", doc: null };
  let text = null;
  try {
    text = storage().getItem(DOC_KEY);
  } catch (err) {
    return { status: "unavailable", doc: null };
  }
  if (text === null) return { status: "empty", doc: null };
  const parsed = L.parseDoc(text);
  return parsed.ok ? { status: "ok", doc: parsed.doc } : { status: "corrupt", doc: null };
}

function writeDoc(doc) {
  try {
    storage().setItem(DOC_KEY, L.serialiseDoc(doc));
    return true;
  } catch (err) {
    return false;
  }
}

function readBackupSettings() {
  try {
    const text = storage().getItem(BACKUP_KEY);
    return text === null ? null : L.cleanBackupSettings(JSON.parse(text));
  } catch (err) {
    return null;
  }
}

function writeBackupSettings(settings) {
  try {
    if (settings) storage().setItem(BACKUP_KEY, JSON.stringify(settings));
    else storage().removeItem(BACKUP_KEY);
    return true;
  } catch (err) {
    return false;
  }
}

function canTrack() {
  return state.pf.status === "ok" || state.pf.status === "empty";
}

function openByTicker(ticker) {
  const doc = state.pf.doc;
  return doc ? doc.open.find((p) => p.ticker === ticker) || null : null;
}

function flash(kind, text) {
  state.flash = { kind, text };
}

// Bring the stored portfolio up to the published prices, and record the day's point.
function syncDoc() {
  const doc = state.pf.doc;
  if (!doc || state.pf.status !== "ok" || !state.book) return;
  const valued = L.revalueDoc(doc, state.book);
  const book = L.usableBook(valued.doc, state.book);
  const pointed = book ? L.recordPoint(valued.doc, book.runDate) : { doc: valued.doc, changed: false };
  if (!valued.changed && !pointed.changed) return;
  state.pf.doc = pointed.doc;
  if (!writeDoc(pointed.doc)) {
    flash("warn", "The latest values could not be saved on this phone. Its storage may be full.");
  }
}

// Change the portfolio. The stored copy is read again first, so a change made in another tab
// is not overwritten; the screen changes only after the new copy has been stored.
function mutate(change) {
  const fresh = readDoc();
  if (fresh.status === "unavailable" || fresh.status === "corrupt") {
    state.pf = fresh;
    flash("warn", storageProblemText(fresh.status));
    return null;
  }
  const base = fresh.doc || L.emptyDoc(newId(), Date.now());
  const result = change(base);
  if (!result.ok) return result;
  const book = L.usableBook(result.doc, state.book);
  const doc = book ? L.recordPoint(result.doc, book.runDate, true).doc : result.doc;
  if (!writeDoc(doc)) {
    state.pf = fresh;
    flash("warn", "That could not be saved on this phone, so nothing was changed. " +
      "The browser's storage may be full or switched off.");
    return null;
  }
  state.pf = { status: "ok", doc };
  scheduleBackup();
  return result;
}

function storageProblemText(status) {
  return status === "corrupt"
    ? "The portfolio saved on this phone could not be read, so tracking is switched off. " +
      "Nothing has been changed. Under Backup in My \u00a3500s you can import a file or " +
      "restore a backup to replace it."
    : "This browser is not letting TraderScore save on this phone (private browsing, or site " +
      "storage switched off), so tracking is switched off.";
}

// ---------------------------------------------------------------------------------- dialog

// A question with two answers. Resolves true only for the confirming button.
function ask({ title, lines, confirm, cancel }) {
  const opener = document.activeElement;
  return new Promise((resolve) => {
    const dialog = el("dialog", "ask");
    if (typeof dialog.showModal !== "function") {
      resolve(window.confirm([title, ...lines].join("\n\n")));
      return;
    }
    const heading = el("h2", "", title);
    heading.id = "ask-title";
    dialog.setAttribute("aria-labelledby", "ask-title");
    dialog.appendChild(heading);
    for (const line of lines) dialog.appendChild(el("p", "", line));
    const row = el("div", "links");
    const no = button("btn", cancel || "Cancel", () => dialog.close("no"));
    const yes = button("btn solid", confirm, () => dialog.close("yes"));
    row.appendChild(no);
    row.appendChild(yes);
    dialog.appendChild(row);
    dialog.addEventListener("close", () => {
      const answer = dialog.returnValue === "yes";
      dialog.remove();
      if (opener && document.contains(opener) && opener.focus) opener.focus();
      resolve(answer);
    });
    document.body.appendChild(dialog);
    dialog.showModal();
    no.focus();
  });
}

// ------------------------------------------------------------------------------ loading

async function fetchJson(url) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(url, { cache: "no-store", signal: controller.signal });
    if (response.status === 404) return { state: "missing" };
    if (!response.ok) return { state: "error" };
    const data = await response.json();
    if (!data || typeof data !== "object" || data.schema !== 1) return { state: "error" };
    return { state: "ok", data };
  } catch (err) {
    return { state: "error" };
  } finally {
    window.clearTimeout(timer);
  }
}

// Raw GitHub first (Pages is not rebuilt by the workflow's own commits), then the Pages copy.
// The file counts as absent only if every source answered 404 (see L.mergeLoads).
async function loadFile(name) {
  const answers = [];
  for (const url of L.dataUrls(FILES[name], location.hostname, location.pathname)) {
    const answer = await fetchJson(url);
    answers.push(answer);
    if (answer.state === "ok") break;
  }
  return L.mergeLoads(answers);
}

function take(name, result) {
  const next = L.applyLoad({ data: state.data[name], seen: state.seen[name] }, result);
  state.data[name] = next.data;         // after an error this is what was held before
  state.seen[name] = next.seen;
  return next.failed;
}

async function refresh() {
  if (state.loading) return;
  state.loading = true;
  $("refresh").setAttribute("aria-busy", "true");
  const names = ["latest", "status", "quotes"];
  if (state.scoresWanted) names.push("scores");
  const results = await Promise.all(names.map(loadFile));
  let failed = false;
  names.forEach((name, i) => {
    if (take(name, results[i])) failed = true;
  });
  state.failed = failed;
  state.fetchedAt = Date.now();
  state.loading = false;
  $("refresh").removeAttribute("aria-busy");
  state.book = L.quoteBook(state.data.quotes);
  state.pf = readDoc();
  syncDoc();
  render();
  autoBackup();
}

// ------------------------------------------------------------------------------- routing

// "#portfolio" and "#all" name views. Any other hash keeps the view that is showing.
function currentView() {
  state.view = L.viewFromHash(location.hash, state.view);
  return state.view;
}

// A fold that stays as the reader left it when the view is built again.
function foldNode(key, label) {
  const fold = el("details", "fold");
  fold.open = L.isFoldOpen(state.folds, key);
  fold.appendChild(el("summary", "", label));
  fold.addEventListener("toggle", () => {
    state.folds = L.setFold(state.folds, key, fold.open);
  });
  return fold;
}

function render() {
  const view = currentView();
  for (const name of ["top", "portfolio", "all"]) {
    $("view-" + name).hidden = name !== view;
    const tab = $("tab-" + name);
    if (name === view) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (view === "all" && !state.scoresWanted) {
    state.scoresWanted = true;
    loadFile("scores").then((result) => {
      if (take("scores", result)) state.failed = true;
      render();
    });
  }
  renderHeader(view);
  renderNotices(view);
  if (view === "top") renderTop();
  else if (view === "portfolio") renderPortfolio();
  else renderAll();
}

function renderHeader(view) {
  const { latest, scores } = state.data;
  let title = "TraderScore";
  let subtitle = "Loading the table";
  if (view === "top") {
    if (latest) subtitle = "Table after " + L.fmtLongDay(latest.run_date);
    else if (state.seen.latest) subtitle = "No table yet";
  } else if (view === "portfolio") {
    title = "My \u00a3500s";
    subtitle = state.book ? "Simulated money. Prices published " + L.fmtDate(state.book.runDate)
      : "Simulated money only";
  } else {
    title = "All companies";
    const day = (scores && scores.run_date) || (latest && latest.run_date);
    subtitle = day ? "Every scored company after " + L.fmtDate(day) : "Every scored company";
  }
  $("title").textContent = title;
  $("subtitle").textContent = subtitle;
  document.title = view === "top" ? "TraderScore" : title + " \u00b7 TraderScore";
}

function noticeNode(kind, text) {
  const node = el("div", "notice notice-" + kind);
  node.appendChild(el("span", "notice-text", text));
  return node;
}

function renderNotices(view) {
  const box = $("notices");
  clear(box);
  if (state.flash) {
    const node = noticeNode(state.flash.kind, state.flash.text);
    const ok = button("btn", "OK", () => {
      state.flash = null;
      renderNotices(currentView());
    });
    ok.setAttribute("aria-label", "Dismiss this message");
    node.appendChild(ok);
    box.appendChild(node);
  }
  if (!canTrack()) box.appendChild(noticeNode("warn", storageProblemText(state.pf.status)));
  if (state.failed) {
    box.appendChild(noticeNode("warn",
      "Could not load the data. Check your connection and refresh."));
  }
  if (!state.seen.latest) return;
  const notices = L.stateNotices(state.data.latest, state.data.status, Date.now());
  for (const notice of notices) {
    if (notice.kind === "empty" && view !== "top") continue;
    const node = noticeNode(notice.kind, notice.text);
    if (notice.actions) {
      const link = external(el("a", notice.kind === "empty" ? "btn" : "", "Open Actions"),
        L.actionsUrl(repo.owner, repo.repo));
      if (notice.kind === "empty") node.appendChild(el("br"));
      node.appendChild(link);
    }
    box.appendChild(node);
  }
}

// ----------------------------------------------------------------------- shared row parts

function colHead(labels, extraClass) {
  const head = el("div", "colhead" + (extraClass ? " " + extraClass : ""));
  head.setAttribute("aria-hidden", "true");
  for (const [text, cls] of labels) head.appendChild(el("div", cls || "", text));
  return head;
}

function pillarsLine(meta, ticker, pillars, extra) {
  meta.appendChild(document.createTextNode(extra ? `${ticker} \u00b7 ${extra}` : ticker));
  const p = pillars || {};
  for (const [letter, key] of [["Q", "quality"], ["V", "value"], ["T", "momentum"]]) {
    meta.appendChild(document.createTextNode(" "));
    meta.appendChild(el("b", "", `${letter} ${L.fmtPts(p[key])}`));
  }
}

// After a view is built again, put the focus back on the control that was used.
function refocus(selector) {
  const node = document.querySelector(`main section:not([hidden]) ${selector}`);
  if (node) node.focus();
}

function rerender(selector) {
  render();
  if (selector) refocus(selector);
}

// One tap opens a simulated position at the latest published close. Nothing leaves the phone.
function track(ticker, name) {
  const result = mutate((doc) => L.trackPosition(doc, state.book, ticker, Date.now()));
  if (result && result.ok) {
    const pos = result.position;
    flash("done", `Tracking ${pos.name}: a simulated \u00a3500 at ` +
      `${L.fmtPrice(pos.entry_price, pos.currency)}, the close on ${L.fmtDate(pos.entry_price_date)}.`);
  } else if (result) {
    flash("warn", L.trackRefusalText(result.reason, name));
  }
  rerender(`[data-track="${ticker}"]`);
}

// Stopping is instant and cannot be undone, so it is asked first.
async function stopTracking(pos, selector) {
  const figures = L.positionFigures(pos);
  const sure = await ask({
    title: `Stop tracking ${pos.name}?`,
    lines: [`The simulated position closes at the latest published close and its result, ` +
      `about ${L.fmtMoney(figures.pnl_gbp, true)} at the last value, is kept in your totals.`,
    "This cannot be undone."],
    confirm: "Stop tracking", cancel: "Keep tracking",
  });
  if (!sure) return;
  const result = mutate((doc) => L.untrackPosition(doc, state.book, pos.id, Date.now()));
  if (result && result.ok) {
    const c = result.closed;
    flash("done", `Stopped tracking ${c.name}. Closed at ${L.fmtPrice(c.exit_price, c.currency)} ` +
      `(${L.fmtDate(c.exit_price_date)}${result.usedMark ? ", the last value held" : ""}): ` +
      `${L.fmtMoney(c.proceeds_gbp)} back, ${L.fmtMoney(c.pnl_gbp, true)}.`);
    state.openPosition = null;
  } else if (result) {
    flash("warn", `${pos.name} is no longer being tracked.`);
  }
  rerender(selector);
}

// "+" when not tracked, a solid "£" when tracked. Both are real buttons.
function trackControl(ticker, name) {
  const pos = openByTicker(ticker);
  const node = button("trk", pos ? "\u00a3" : "+");
  node.dataset.track = ticker;
  const selector = `[data-track="${ticker}"]`;
  if (pos) {
    node.classList.add("on");
    node.setAttribute("aria-label", `Tracking ${name}. Stop tracking`);
    node.addEventListener("click", () => stopTracking(pos, selector));
  } else {
    node.setAttribute("aria-label", `Track ${name} with a simulated \u00a3500`);
    node.addEventListener("click", () => track(ticker, name));
  }
  if (!canTrack()) {
    node.disabled = true;
    node.setAttribute("aria-label", `Tracking is off: this browser cannot save. ${name}`);
  }
  return node;
}

function kv(list, label, value) {
  list.appendChild(el("dt", "", label));
  list.appendChild(el("dd", "", value));
}

// ------------------------------------------------------------------------------ top 10

function renderTop() {
  const body = $("top-body");
  clear(body);
  const { latest, status } = state.data;
  if (!latest) return;
  const top = Array.isArray(latest.top) ? latest.top : [];

  body.appendChild(colHead([["Pos"], [""], ["Company"], ["Pts", "r"], ["Track", "c"]]));
  const list = el("ol", "table");
  for (const row of top) list.appendChild(topRow(row));
  body.appendChild(list);

  body.appendChild(el("p", "legend", "PTS is the model score out of 100. Q quality, V value, " +
    "T trend (momentum). Arrows show places moved since the last run, N is new. Tap a name " +
    "for the detail."));
  body.appendChild(el("p", "legend", "+ starts a simulated \u00a3500 position at the latest " +
    "published close, kept on this phone only. \u00a3 marks a company you are tracking; tap it " +
    "to stop."));
  body.appendChild(el("p", "legend", "A screen result from public data, not advice."));

  const left = Array.isArray(latest.left) ? latest.left : [];
  if (left.length) {
    body.appendChild(el("h3", "section-head", "Left the top 10"));
    const out = el("ul", "plain-list");
    for (const item of left) {
      const now = item.rank ? `now ${item.rank}` : "not scored today";
      out.appendChild(el("li", "", `${item.name} (${item.ticker}): was ${item.previous_rank}, ${now}`));
    }
    body.appendChild(out);
  }
  body.appendChild(coverageFold(latest, status));
}

function topRow(row) {
  const item = el("li");
  const line = el("div", "row");
  line.appendChild(el("span", "pos", row.rank));

  const marker = L.moveMarker(row.move);
  const mv = el("span", "mv mv-" + marker.kind);
  if (marker.text) {
    const shown = el("span", "", marker.text);
    shown.setAttribute("aria-hidden", "true");
    mv.appendChild(shown);
    mv.appendChild(el("span", "sr", marker.label));
  }
  line.appendChild(mv);

  const isOpen = state.openTop === row.ticker;
  const detailId = "top-detail-" + row.rank;
  const name = el("button", "co");
  name.type = "button";
  name.setAttribute("aria-expanded", String(isOpen));
  name.setAttribute("aria-controls", detailId);
  name.appendChild(el("span", "co-name", row.name));
  const meta = el("span", "co-meta");
  pillarsLine(meta, row.ticker, row.pillars);
  name.appendChild(meta);
  name.addEventListener("click", () => {
    state.openTop = isOpen ? null : row.ticker;      // only one row open at a time
    renderTop();
    refocus(`[aria-controls="${detailId}"]`);
  });
  line.appendChild(name);

  const pts = el("span", "pts", L.fmtPts(row.score));
  pts.setAttribute("aria-label", `Model score ${L.fmtScore(row.score)}`);
  line.appendChild(pts);
  line.appendChild(trackControl(row.ticker, row.name));
  item.appendChild(line);

  const detail = topDetail(row);
  detail.id = detailId;
  detail.hidden = !isOpen;
  item.appendChild(detail);
  return item;
}

function topDetail(row) {
  const box = el("div", "detail");
  const m = row.metrics || {};
  box.appendChild(el("p", "lead", row.name));
  const where = [row.ticker, row.region, row.country, row.industry || row.sector]
    .filter((x) => typeof x === "string" && x);
  box.appendChild(el("p", "sub", where.join(", ")));
  const moved = L.movementText(row.move);
  if (moved) box.appendChild(el("p", "sub", moved));

  box.appendChild(el("h3", "", `Model score ${L.fmtScore(row.score)}`));
  const points = el("dl", "kv");
  const names = { quality: "Quality", value: "Value", momentum: "Trend (momentum)" };
  for (const p of L.pillarPoints(row.pillars)) {
    kv(points, `${names[p.key]} ${L.fmtScore(p.score)} \u00d7 ${Math.round(p.weight * 100)}%`,
      p.points === null ? "\u2013" : p.points.toFixed(1) + " pts");
  }
  box.appendChild(points);

  box.appendChild(el("h3", "", "Quality"));
  const quality = el("dl", "kv");
  kv(quality, "Return on equity", L.fmtPct(m.roe, false, 1));
  kv(quality, "Return on assets", L.fmtPct(m.roa, false, 1));
  kv(quality, "Operating margin", L.fmtPct(m.op_margin, false, 1));
  kv(quality, "Cash conversion (free cash flow / profit)", L.fmtTimes(m.cash_conv));
  box.appendChild(quality);

  box.appendChild(el("h3", "", "Value"));
  const value = el("dl", "kv");
  kv(value, "Free cash flow yield", L.fmtPct(m.fcf_yield, false, 1));
  kv(value, "Earnings yield", L.fmtPct(m.earn_yield, false, 1));
  kv(value, "EBITDA / enterprise value", L.fmtPct(m.ebitda_ev, false, 1));
  box.appendChild(value);

  box.appendChild(el("h3", "", "Trend"));
  const trend = el("dl", "kv");
  kv(trend, "12 months, leaving out the latest month", L.fmtPct(m.mom_12_1, true, 1));
  kv(trend, "6 months", L.fmtPct(m.mom_6, true, 1));
  box.appendChild(trend);

  box.appendChild(el("h3", "", "Facts"));
  const facts = el("dl", "kv");
  kv(facts, "Net debt / EBITDA", L.netDebtText(m.net_debt_ebitda));
  kv(facts, "Market value", L.fmtCap(row.mcap_gbp));
  kv(facts, `Last close, ${L.fmtDate(row.price_date)}`, L.fmtPrice(row.price, row.currency));
  kv(facts, "Fundamentals fetched", L.fmtDate(row.fundamentals_date));
  kv(facts, "Compared with", row.peer_group === "sector" ? "its sector" : "all companies");
  box.appendChild(facts);

  const flags = Array.isArray(row.flags) ? row.flags : [];
  if (flags.length) {
    const notes = el("ul", "notes");
    for (const flag of flags) notes.appendChild(el("li", "", L.flagText(flag)));
    box.appendChild(notes);
  }
  const links = el("div", "links");
  if (openByTicker(row.ticker)) {
    box.appendChild(el("p", "wait", "Tracking with a simulated \u00a3500."));
    const go = el("a", "btn", "See My \u00a3500s");
    go.href = "#portfolio";
    links.appendChild(go);
  }
  links.appendChild(external(el("a", "btn", "Look up on Yahoo Finance"), L.yahooUrl(row.ticker)));
  box.appendChild(links);
  return box;
}

function coverageFold(latest, status) {
  const fold = foldNode("coverage", "Data coverage");
  const body = el("div", "fold-body");
  const facts = el("dl", "kv");
  const uni = (status && status.universe) || {};
  const fund = (status && status.fundamentals) || {};
  kv(facts, "Companies scored", latest.scored);
  kv(facts, "Companies in the universe", uni.total ?? "\u2013");
  kv(facts, "Left out as financial or property", uni.excluded ?? "\u2013");
  kv(facts, "With current fundamentals", uni.with_fundamentals ?? "\u2013");
  kv(facts, "Median age of fundamentals",
    typeof fund.median_age_days === "number" ? `${fund.median_age_days} days` : "\u2013");
  const saved = L.savedIndices(status && status.indices);
  kv(facts, "Indices using a saved list", saved.length ? String(saved.length) : "None");
  body.appendChild(facts);
  if (saved.length) {
    const list = el("ul", "notes");
    for (const item of saved) {
      const name = INDEX_NAMES[item.name] || item.name;
      list.appendChild(el("li", "", item.source === "missing" ? `${name}: no list available`
        : `${name}: list saved ${L.fmtDate(item.date)}`));
    }
    body.appendChild(list);
  }
  const reasons = L.topReasons(status && status.unscored);
  if (reasons.length) {
    body.appendChild(el("h3", "", "Main reasons companies were not scored"));
    const list = el("ul", "notes");
    for (const r of reasons) list.appendChild(el("li", "", `${r.count}: ${r.text}`));
    body.appendChild(list);
  }
  fold.appendChild(body);
  return fold;
}

// --------------------------------------------------------------------------- portfolio

function plText(amount, fraction) {
  const mark = L.plMarker(amount);
  return { mark, text: `${mark.arrow} ${L.fmtMoney(amount, true)} (${L.fmtPct(fraction, true)})` };
}

function renderPortfolio() {
  const body = $("pf-body");
  clear(body);
  const doc = state.pf.status === "ok" ? state.pf.doc : null;
  if (!doc || L.isEmptyDoc(doc)) {
    if (canTrack()) {
      body.appendChild(el("p", "empty", "Nothing tracked yet. Use + on any company to start " +
        "a simulated \u00a3500 position. It is kept on this phone only."));
      const go = el("a", "btn", "Go to the table");
      go.href = "#top";
      const wrap = el("div", "more");
      wrap.appendChild(go);
      body.appendChild(wrap);
    }
    body.appendChild(backupSection());
    return;
  }

  const view = L.summarise(doc);
  const s = view.summary;
  const sum = el("div", "sum");
  sum.appendChild(el("p", "sum-label", "Total paper value"));
  sum.appendChild(el("p", "sum-total", L.fmtMoney(s.total_value)));
  const total = plText(s.pnl, s.pnl_pct);
  const line = el("p", "sum-pl " + total.mark.kind, total.text);
  line.setAttribute("aria-label", `${total.mark.word}: ${L.fmtMoney(s.pnl, true)}, ` +
    L.fmtPct(s.pnl_pct, true));
  sum.appendChild(line);
  const sub = el("p", "sum-sub");
  for (const part of [`${L.fmtMoney(s.contributed)} put in`,
    `Open positions ${L.fmtMoney(s.unrealised, true)}`,
    `Closed positions ${L.fmtMoney(s.realised, true)}`]) {
    sub.appendChild(el("span", "nw", part));
  }
  sum.appendChild(sub);
  body.appendChild(sum);

  body.appendChild(chartBlock(doc));

  // One grid for the heading and every row, so the two money columns are as wide as their
  // widest figure and stay lined up (style.css, .pf-grid).
  const open = view.open.slice().sort((a, b) => (a.opened_at < b.opened_at ? 1 : -1));
  const closed = view.closed.slice().reverse();
  const openGrid = el("div", "pf-grid");
  openGrid.appendChild(colHead([[`Open \u00b7 ${open.length}`], ["Value", "r"], ["Profit", "r"]],
    "pf-head"));
  const list = el("ol", "table");
  open.forEach((pos, i) => list.appendChild(positionRow(pos, i)));
  openGrid.appendChild(list);
  body.appendChild(openGrid);
  if (!open.length) body.appendChild(el("p", "legend", "No open positions."));

  if (closed.length) {
    const fold = foldNode("closed", `Closed positions \u00b7 ${closed.length}`);
    const inner = el("div", "fold-body flush pf-grid");
    inner.appendChild(colHead([["Company"], ["Proceeds", "r"], ["Profit", "r"]], "pf-head"));
    const rows = el("ol", "table");
    closed.forEach((pos, i) => rows.appendChild(closedRow(pos, i)));
    inner.appendChild(rows);
    fold.appendChild(inner);
    body.appendChild(fold);
  }
  body.appendChild(el("p", "legend", "Paper values only, at the latest published close. " +
    "Dividends, dealing costs, spreads and tax are not included. Currency changes are."));
  body.appendChild(el("p", "legend", "\u25b2 and + mark a profit, \u25bc and \u2212 a loss. " +
    "Each position starts as a simulated \u00a3500."));
  body.appendChild(backupSection());
}

function numCell(main, small, kind) {
  const cell = el("div", "num" + (kind ? " " + kind : ""), main);
  if (small) cell.appendChild(el("small", "", small));
  return cell;
}

function standing(ticker) {
  const top = state.data.latest && Array.isArray(state.data.latest.top) ? state.data.latest.top : [];
  const found = top.find((r) => r && r.ticker === ticker) ||
    L.scoreRows(state.data.scores).find((r) => r.ticker === ticker);
  if (found) return `${found.rank} (score ${L.fmtScore(found.score)})`;
  if (state.book && !state.book.rows.has(ticker)) return "Not in today\u2019s prices";
  return state.seen.scores ? "Not scored" : "Outside the top 10";
}

function splitNotes(pos, notes) {
  if (pos.splits.length) {
    notes.appendChild(el("li", "", "Units and entry price were adjusted for a share split."));
  }
  if (pos.split_gap) {
    notes.appendChild(el("li", "", "This position went more than two years without being " +
      "valued, longer than the published list of share splits, so a split may have been missed."));
  }
}

function positionRow(pos, index) {
  const item = el("li");
  const line = el("div", "row pf-row");
  const isOpen = state.openPosition === pos.id;
  const detailId = "pf-detail-" + index;
  const name = el("button", "co");
  name.type = "button";
  name.setAttribute("aria-expanded", String(isOpen));
  name.setAttribute("aria-controls", detailId);
  name.appendChild(el("span", "co-name", pos.name));
  // Short enough to stay whole beside five-figure values at 320 px; the detail says more.
  const states = { stale: "No new price", suspect: "Price not used", no_price: "No price today",
    no_fx: "No exchange rate" };
  name.appendChild(el("span", "co-meta", states[pos.price_state] ||
    `${pos.ticker} \u00b7 since ${L.fmtShortDate(pos.opened_at)}`));
  name.addEventListener("click", () => {
    state.openPosition = isOpen ? null : pos.id;
    renderPortfolio();
    refocus(`[aria-controls="${detailId}"]`);
  });
  line.appendChild(name);
  line.appendChild(numCell(L.fmtMoney(pos.value_gbp)));
  const mark = L.plMarker(pos.pnl_gbp);
  const pl = numCell(L.fmtMoney(pos.pnl_gbp, true), `${mark.arrow} ${L.fmtPct(pos.pnl_pct, true)}`,
    mark.kind);
  pl.setAttribute("aria-label", `${mark.word} ${L.fmtMoney(pos.pnl_gbp, true)}, ` +
    L.fmtPct(pos.pnl_pct, true));
  line.appendChild(pl);
  item.appendChild(line);

  const box = el("div", "detail");
  box.id = detailId;
  box.hidden = !isOpen;
  box.appendChild(el("p", "lead", pos.name));
  box.appendChild(el("p", "sub", `${pos.ticker}, tracked since ${L.fmtDate(pos.opened_at)}`));
  const facts = el("dl", "kv");
  kv(facts, `Entry price, ${L.fmtDate(pos.entry_price_date)}`, L.fmtPrice(pos.entry_price, pos.currency));
  kv(facts, `Latest price, ${L.fmtDate(pos.price_date)}`, L.fmtPrice(pos.price, pos.currency));
  kv(facts, "Units", L.fmtUnits(pos.units));
  kv(facts, "Model rank today", standing(pos.ticker));
  box.appendChild(facts);
  box.appendChild(el("p", "sub", `Share price ${L.fmtMoney(pos.price_effect_gbp, true)}, ` +
    `currency ${L.fmtMoney(pos.fx_effect_gbp, true)}`));
  const notes = el("ul", "notes");
  const why = L.priceStateText(pos, state.book ? state.book.runDate : null);
  if (why) notes.appendChild(el("li", "", why));
  splitNotes(pos, notes);
  if (notes.childNodes.length) box.appendChild(notes);
  const links = el("div", "links");
  const stop = button("btn", "Stop tracking",
    () => stopTracking(pos, `[aria-controls="pf-detail-0"]`));
  stop.dataset.stop = pos.ticker;
  stop.setAttribute("aria-label", `Stop tracking ${pos.name}`);
  links.appendChild(stop);
  links.appendChild(external(el("a", "btn", "Yahoo Finance"), L.yahooUrl(pos.ticker)));
  box.appendChild(links);
  item.appendChild(box);
  return item;
}

// A closed position opens like an open one, so the whole record can be read on a narrow screen.
function closedRow(pos, index) {
  const item = el("li");
  const line = el("div", "row pf-row");
  const isOpen = state.openClosed === pos.id;
  const detailId = "pf-closed-" + index;
  const name = el("button", "co");
  name.type = "button";
  name.setAttribute("aria-expanded", String(isOpen));
  name.setAttribute("aria-controls", detailId);
  name.appendChild(el("span", "co-name", pos.name));
  name.appendChild(el("span", "co-meta", `${pos.ticker} \u00b7 ${L.fmtShortDate(pos.closed_at)}`));
  name.addEventListener("click", () => {
    state.openClosed = isOpen ? null : pos.id;
    renderPortfolio();
    refocus(`[aria-controls="${detailId}"]`);
  });
  line.appendChild(name);
  line.appendChild(numCell(L.fmtMoney(pos.proceeds_gbp)));
  const mark = L.plMarker(pos.pnl_gbp);
  const pl = numCell(L.fmtMoney(pos.pnl_gbp, true), `${mark.arrow} ${L.fmtPct(pos.pnl_pct, true)}`,
    mark.kind);
  pl.setAttribute("aria-label", `${mark.word} ${L.fmtMoney(pos.pnl_gbp, true)}, ` +
    L.fmtPct(pos.pnl_pct, true));
  line.appendChild(pl);
  item.appendChild(line);

  const box = el("div", "detail");
  box.id = detailId;
  box.hidden = !isOpen;
  box.appendChild(el("p", "lead", pos.name));
  const facts = el("dl", "kv");
  box.appendChild(el("p", "sub", `${pos.ticker}, tracked from ${L.fmtDate(pos.opened_at)} ` +
    `to ${L.fmtDate(pos.closed_at)}`));
  kv(facts, `Entry price, ${L.fmtDate(pos.entry_price_date)}`, L.fmtPrice(pos.entry_price, pos.currency));
  kv(facts, `Exit price, ${L.fmtDate(pos.exit_price_date)}`, L.fmtPrice(pos.exit_price, pos.currency));
  kv(facts, "Units", L.fmtUnits(pos.units));
  kv(facts, "Put in", L.fmtMoney(pos.cost_gbp));
  kv(facts, "Proceeds", L.fmtMoney(pos.proceeds_gbp));
  kv(facts, "Profit or loss", `${L.fmtMoney(pos.pnl_gbp, true)} (${L.fmtPct(pos.pnl_pct, true)})`);
  box.appendChild(facts);
  box.appendChild(el("p", "sub", `Share price ${L.fmtMoney(pos.price_effect_gbp, true)}, ` +
    `currency ${L.fmtMoney(pos.fx_effect_gbp, true)}`));
  const notes = el("ul", "notes");
  if (pos.used_mark) {
    notes.appendChild(el("li", "", "No usable price was published on the day it was closed, " +
      "so the last value held was used."));
  }
  splitNotes(pos, notes);
  if (notes.childNodes.length) box.appendChild(notes);
  item.appendChild(box);
  return item;
}

function chartBlock(doc) {
  const wrap = el("div", "chart-wrap");
  const model = L.chartModel(doc.history, state.range);

  const ranges = el("div", "ranges");
  ranges.setAttribute("role", "group");
  ranges.setAttribute("aria-label", "Chart period");
  for (const [key, label, spoken] of [["1m", "1M", "1 month"], ["3m", "3M", "3 months"],
    ["all", "All", "All"]]) {
    const choice = button("btn", label, () => {
      state.range = key;
      state.chartIndex = -1;
      renderPortfolio();
      refocus(`.ranges [aria-label="${spoken}"]`);
    });
    choice.setAttribute("aria-pressed", String(state.range === key));
    choice.setAttribute("aria-label", spoken);
    ranges.appendChild(choice);
  }
  wrap.appendChild(ranges);

  const read = el("p", "chart-read");
  if (model.kind === "empty") {
    read.textContent = "The chart starts once the latest prices have loaded.";
    wrap.appendChild(read);
    return wrap;
  }

  const box = el("div", "chart-box");
  box.tabIndex = 0;
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Paper value chart. Left and right arrow keys read each " +
    "recorded day.");
  const chart = svg("svg", { viewBox: `0 0 ${model.width} ${model.height}`, class: "chart",
    role: "img", "aria-label": model.summary });
  const plotRight = model.width - model.pad.right;
  for (const tick of model.yTicks) {
    chart.appendChild(svg("line", { class: "grid", x1: model.pad.left, x2: plotRight,
      y1: tick.y, y2: tick.y }));
    const label = svg("text", { x: model.pad.left - 6, y: tick.y + 4, "text-anchor": "end" });
    label.textContent = tick.label;
    chart.appendChild(label);
  }
  const last = model.points[model.points.length - 1];
  const baseY = model.height - 7;
  const firstLabel = svg("text", { x: model.pad.left, y: baseY });
  firstLabel.textContent = model.xLabels[0];
  chart.appendChild(firstLabel);
  if (model.xLabels.length > 1) {
    const lastLabel = svg("text", { x: plotRight, y: baseY, "text-anchor": "end" });
    lastLabel.textContent = model.xLabels[1];
    chart.appendChild(lastLabel);
  }
  if (model.kind === "line") {
    chart.appendChild(svg("path", { class: "put", d: model.putPath }));
    chart.appendChild(svg("path", { class: "value", d: model.valuePath }));
    // Each recorded day is marked, so a long straight stretch reads as a gap, not as data.
    if (model.points.length <= 90) {
      for (const p of model.points.slice(0, -1)) {
        chart.appendChild(svg("rect", { class: "dot", x: p.x - 2, y: p.y - 2, width: 4, height: 4 }));
      }
    }
  }
  chart.appendChild(svg("rect", { class: "dot", x: last.x - 4, y: last.y - 4, width: 8, height: 8 }));
  for (const item of model.endLabels) {
    const label = svg("text", { class: item.key === "value" ? "end" : "", x: item.x, y: item.y + 4 });
    label.textContent = item.text;
    chart.appendChild(label);
  }

  const cursor = svg("line", { class: "cursor", y1: model.pad.top - 4,
    y2: model.height - model.pad.bottom, x1: -10, x2: -10 });
  chart.appendChild(cursor);
  box.appendChild(chart);
  wrap.appendChild(box);

  const base = model.note || "Solid line: total paper value. Dashed: amount put in. The line " +
    "joins the days the app was opened; other days have no point. Tap the chart for a day.";
  const show = (index) => {
    state.chartIndex = index;
    const p = model.points[index];
    if (!p) {
      read.textContent = base;
      cursor.setAttribute("x1", -10);
      cursor.setAttribute("x2", -10);
      return;
    }
    cursor.setAttribute("x1", p.x);
    cursor.setAttribute("x2", p.x);
    read.textContent = `${L.fmtDate(p.date)}: value ${L.fmtMoney(p.value)}, ` +
      `${L.fmtMoney(p.put)} put in, ${L.fmtMoney(p.value - p.put, true)}`;
  };
  const fromPointer = (event) => {
    const rect = chart.getBoundingClientRect();
    if (!rect.width) return;
    show(L.nearestPoint(model.points, (event.clientX - rect.left) / rect.width * model.width));
  };
  chart.addEventListener("pointerdown", fromPointer);
  chart.addEventListener("pointermove", (event) => {
    if (event.pointerType === "mouse" || event.buttons || event.pressure > 0) fromPointer(event);
  });
  box.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const from = state.chartIndex < 0 ? model.points.length - 1 : state.chartIndex;
    const step = event.key === "ArrowLeft" ? -1 : 1;
    show(Math.max(0, Math.min(model.points.length - 1,
      state.chartIndex < 0 ? from : from + step)));
  });
  read.setAttribute("aria-live", "polite");
  show(state.chartIndex >= 0 && state.chartIndex < model.points.length ? state.chartIndex : -1);
  wrap.appendChild(read);
  return wrap;
}

// ------------------------------------------------------------------------------- backup

function isoNow() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
}

// Requests for the backup go to api.github.com only (backup.js builds every URL).
function netFetch(url, init) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 20000);
  return window.fetch(url, { ...init, signal: controller.signal })
    .finally(() => window.clearTimeout(timer));
}

function renderBackupBox() {
  const old = $("backup-box");
  if (!old) return;
  const hadFocus = old.contains(document.activeElement);
  const fresh = backupSection();
  old.replaceWith(fresh);
  if (hadFocus) $("backup-status").focus();
}

function field(id, labelText, type, value, onInput) {
  const wrap = el("div", "field");
  const label = el("label", "", labelText);
  label.htmlFor = id;
  const input = el("input");
  input.id = id;
  input.type = type;
  input.value = value;
  input.autocomplete = "off";
  input.spellcheck = false;
  input.setAttribute("autocapitalize", "off");
  input.setAttribute("autocorrect", "off");
  input.addEventListener("input", () => onInput(input.value));
  wrap.appendChild(label);
  wrap.appendChild(input);
  return wrap;
}

function backupSection() {
  const b = state.backup;
  const box = el("section", "backup");
  box.id = "backup-box";
  box.setAttribute("aria-labelledby", "backup-head");
  const head = el("h3", "section-head", "Backup");
  head.id = "backup-head";
  box.appendChild(head);
  const body = el("div", "backup-body");
  body.appendChild(el("p", "", "Your simulated positions are kept only in this browser on this " +
    "phone. Clearing the browser\u2019s data, or changing phone, loses them unless you have a " +
    "backup."));

  const doc = state.pf.status === "ok" ? state.pf.doc : null;
  const busy = Boolean(b.busy);

  body.appendChild(el("h4", "", "File"));
  const files = el("div", "links");
  const exportBtn = button("btn", "Export file", exportFile);
  exportBtn.disabled = !doc;
  files.appendChild(exportBtn);
  const picker = el("input", "sr");
  picker.type = "file";
  picker.id = "import-file";
  picker.accept = ".json,application/json";
  picker.tabIndex = -1;
  picker.setAttribute("aria-hidden", "true");
  picker.addEventListener("change", () => {
    const file = picker.files && picker.files[0];
    picker.value = "";
    if (file) importFile(file);
  });
  files.appendChild(button("btn", "Import file", () => picker.click()));
  files.appendChild(picker);
  body.appendChild(files);
  const fileMsg = el("p", "msg", state.fileMessage);
  fileMsg.id = "file-status";
  fileMsg.setAttribute("aria-live", "polite");
  body.appendChild(fileMsg);

  body.appendChild(el("h4", "", "Private GitHub repo"));
  if (state.pf.status === "unavailable") {
    body.appendChild(el("p", "", "A backup to GitHub needs this browser\u2019s storage, which " +
      "is switched off."));
  } else if (b.settings) {
    const s = b.settings;
    const facts = el("dl", "kv");
    kv(facts, "Backup repo", s.repo);
    kv(facts, "Last backup", s.last_success ? L.fmtDate(s.last_success) : "Never");
    if (s.last_attempt && s.last_result && s.last_result !== "ok") {
      kv(facts, "Last attempt", `${L.fmtDate(s.last_attempt)}, did not work`);
    }
    body.appendChild(facts);
    body.appendChild(el("p", "", "Backs up weekly when you open the app, and after each " +
      "change. The token is kept on this phone and is sent only to api.github.com."));
    const row = el("div", "links");
    const now = button("btn", "Back up now", () => runBackup());
    const restore = button("btn", "Restore from backup", restoreBackup);
    const remove = button("btn", "Remove token from this phone", removeToken);
    for (const control of [now, restore, remove]) {
      control.disabled = busy;
      row.appendChild(control);
    }
    now.disabled = busy || !doc;
    body.appendChild(row);
  } else {
    body.appendChild(el("p", "", "Optional. Make a private repo of your own, and a " +
      "fine-grained token limited to that one repo with Contents set to read and write. The " +
      "token is kept on this phone and is sent only to api.github.com. A public repo is refused."));
    const form = el("form", "backup-form");
    form.noValidate = true;
    form.appendChild(field("backup-repo", "Backup repo (owner/name)", "text", b.formRepo,
      (value) => { b.formRepo = value; }));
    form.appendChild(field("backup-token", "Token", "password", b.formToken,
      (value) => { b.formToken = value; }));
    const save = el("button", "btn", "Check and save");
    save.type = "submit";
    save.disabled = busy;
    const row = el("div", "links");
    row.appendChild(save);
    form.appendChild(row);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      saveBackupSettings();
    });
    body.appendChild(form);
  }
  const status = el("p", "msg", b.busy || b.message);
  status.id = "backup-status";
  status.tabIndex = -1;
  status.setAttribute("aria-live", "polite");
  body.appendChild(status);
  box.appendChild(body);
  return box;
}

function exportFile() {
  const doc = state.pf.doc;
  if (!doc) return;
  let url = "";
  try {
    const text = L.serialiseDoc(doc, true) + "\n";
    url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    const link = el("a");
    link.href = url;
    link.download = `traderscore-portfolio-${isoNow().slice(0, 10)}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    state.fileMessage = `Exported ${L.describeText(L.describeDoc(doc))}. The file does not ` +
      "contain the token.";
  } catch (err) {
    state.fileMessage = "The file could not be made.";
  }
  if (url) window.setTimeout(() => URL.revokeObjectURL(url), 30000);
  renderBackupBox();
}

// Show what a document holds and ask before it replaces what is on the phone.
async function offerReplace(doc, source) {
  const here = state.pf.status === "ok" ? state.pf.doc : null;
  const sure = await ask({
    title: "Replace what is on this phone?",
    lines: [`The ${source} holds ${L.describeText(L.describeDoc(doc))}.`,
      `This phone holds ${here ? L.describeText(L.describeDoc(here)) : "no positions"}.`,
      "Replacing cannot be undone."],
    confirm: "Replace", cancel: "Keep what is here",
  });
  if (!sure) return "kept";
  if (!storageWorks() || !writeDoc(doc)) return "failed";
  state.pf = { status: "ok", doc };
  state.openPosition = null;
  state.openClosed = null;
  state.chartIndex = -1;
  syncDoc();
  return "replaced";
}

const REPLACE_TEXT = {
  kept: "Nothing was changed.",
  failed: "It could not be saved on this phone, so nothing was changed.",
};

async function importFile(file) {
  let parsed = { ok: false, error: "The file is too large to be a TraderScore portfolio." };
  if (file.size <= L.MAX_IMPORT_BYTES) {
    try {
      parsed = L.parseDoc(await file.text());
    } catch (err) {
      parsed = { ok: false, error: "The file could not be read." };
    }
  }
  if (!parsed.ok) {
    state.fileMessage = "Not imported. " + parsed.error;
    renderBackupBox();
    return;
  }
  const outcome = await offerReplace(parsed.doc, "file");
  state.fileMessage = REPLACE_TEXT[outcome] || "Imported from the file.";
  if (outcome === "replaced") scheduleBackup();
  render();
}

async function saveBackupSettings() {
  const b = state.backup;
  if (b.busy) return;
  const repoName = L.parseRepo(b.formRepo);
  const token = b.formToken.trim();
  if (!repoName || !L.isTokenShaped(token)) {
    b.message = "Not saved. " + L.backupText(repoName ? "bad_form" : "bad_repo");
    renderBackupBox();
    return;
  }
  const settings = { schema: L.BACKUP_SCHEMA, repo: `${repoName.owner}/${repoName.name}`, token,
    last_success: null, last_attempt: null, last_result: null };
  b.busy = "Checking the repo\u2026";
  renderBackupBox();
  // The token is saved only after GitHub has confirmed that it can read a PRIVATE repo.
  const check = await B.checkRepo(netFetch, settings);
  if (!check.ok) {
    b.busy = "";
    b.message = "Not saved. " + L.backupText(check.code);
    renderBackupBox();
    return;
  }
  if (!writeBackupSettings(settings)) {
    b.busy = "";
    b.message = "Not saved. This browser is not letting TraderScore save on this phone.";
    renderBackupBox();
    return;
  }
  b.settings = settings;
  b.formToken = "";
  b.formRepo = "";
  const current = await B.readBackup(netFetch, settings);
  b.busy = "";
  const local = state.pf.status === "ok" ? state.pf.doc : null;
  if (current.ok && current.doc && !L.isEmptyDoc(current.doc) && L.isEmptyDoc(local)) {
    b.message = "Saved. There is a backup in that repo.";
    renderBackupBox();
    const outcome = await offerReplace(current.doc, "backup in that repo");
    b.message = outcome === "replaced" ? "Saved, and restored from the backup."
      : "Saved. " + REPLACE_TEXT[outcome];
    render();
    return;
  }
  b.message = "Saved.";
  renderBackupBox();
  if (local && !L.isEmptyDoc(local)) runBackup({ auto: true });
}

// One backup at a time. A change made while one is running starts another afterwards.
async function runBackup({ auto = false, force = false } = {}) {
  const b = state.backup;
  if (!b.settings) return;
  if (b.busy) {
    b.again = true;
    return;
  }
  const doc = state.pf.status === "ok" ? state.pf.doc : null;
  if (!doc) return;
  b.busy = "Backing up\u2026";
  renderBackupBox();
  const at = isoNow();
  const result = await B.writeBackup(netFetch, b.settings, doc, { force, day: at });
  b.busy = "";
  const stored = readBackupSettings();
  if (stored && stored.token === b.settings.token) {     // not removed in the meantime
    b.settings = { ...stored, last_attempt: at, last_result: result.code,
      last_success: result.ok ? at : stored.last_success };
    writeBackupSettings(b.settings);                     // a failure here loses only the date
  }
  b.message = result.ok ? "Backed up." : L.backupText(result.code);
  renderBackupBox();
  if (!result.ok && !auto && !force &&
      ["different", "newer", "empty", "bad_file"].includes(result.code)) {
    const sure = await ask({
      title: "Replace the backup in the repo?",
      lines: [L.backupText(result.code),
        "Replacing it puts what is on this phone in its place. Earlier versions stay in that " +
        "repo\u2019s history on GitHub."],
      confirm: "Replace the backup", cancel: "Leave it",
    });
    if (sure) {
      await runBackup({ force: true });
      return;
    }
  }
  if (b.again) {
    b.again = false;
    scheduleBackup();
  }
}

// After a change: wait a moment (several taps make one backup), then back up.
function scheduleBackup() {
  const b = state.backup;
  if (!b.settings) return;
  window.clearTimeout(b.timer);
  b.timer = window.setTimeout(() => runBackup({ auto: true }), BACKUP_DELAY_MS);
}

// "Weekly": once per opening of the app, if the last backup that worked is 7 or more days
// old or there has never been one. It runs beside the page and never holds it up.
function autoBackup() {
  const b = state.backup;
  if (b.autoTried) return;
  b.autoTried = true;
  const doc = state.pf.status === "ok" ? state.pf.doc : null;
  if (doc && !L.isEmptyDoc(doc) && L.backupDue(b.settings, Date.now())) runBackup({ auto: true });
}

async function restoreBackup() {
  const b = state.backup;
  if (!b.settings || b.busy) return;
  b.busy = "Reading the backup\u2026";
  renderBackupBox();
  const got = await B.fetchBackup(netFetch, b.settings);
  b.busy = "";
  b.message = got.ok ? "" : L.backupText(got.code);
  renderBackupBox();
  if (!got.ok) return;
  const outcome = await offerReplace(got.doc, "backup");
  b.message = REPLACE_TEXT[outcome] || "Restored from the backup.";
  render();
}

async function removeToken() {
  const b = state.backup;
  const sure = await ask({
    title: "Remove the token from this phone?",
    lines: ["Backups stop until a token is entered again. The backup already in the repo is " +
      "not touched. To cancel the token itself, delete it in GitHub\u2019s settings."],
    confirm: "Remove token", cancel: "Keep it",
  });
  if (!sure) return;
  window.clearTimeout(b.timer);
  b.message = writeBackupSettings(null) ? "The token and repo name were removed from this phone."
    : "The token could not be removed: this browser is not letting TraderScore change its storage.";
  b.settings = readBackupSettings();
  renderBackupBox();
}

// ------------------------------------------------------------------------ all companies

function renderAll() {
  const body = $("all-body");
  if (!body.firstChild) {
    const search = el("div", "search");
    const label = el("label", "", "Search name or ticker");
    label.htmlFor = "all-search";
    const input = el("input");
    input.id = "all-search";
    input.type = "search";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.setAttribute("autocapitalize", "off");
    input.setAttribute("enterkeyhint", "search");
    input.addEventListener("input", () => {
      state.query = input.value;
      state.shown = L.PAGE_SIZE;
      renderAllList();
    });
    search.appendChild(label);
    search.appendChild(input);
    const count = el("p", "");
    count.id = "all-count";
    count.setAttribute("aria-live", "polite");
    search.appendChild(count);
    body.appendChild(search);
    const results = el("div");
    results.id = "all-results";
    body.appendChild(results);
  }
  renderAllList();
}

function renderAllList() {
  const results = $("all-results");
  const count = $("all-count");
  clear(results);
  if (!state.seen.scores) {
    count.textContent = state.failed ? "The list could not be loaded." : "Loading the list";
    return;
  }
  const rows = L.scoreRows(state.data.scores);
  if (!rows.length) {
    count.textContent = "No scored companies yet. The list appears after the first run.";
    return;
  }
  const found = L.filterScores(rows, state.query);
  const showing = found.slice(0, state.shown);
  count.textContent = state.query.trim()
    ? `${found.length} of ${rows.length} companies match`
    : `${rows.length} companies scored. Any of them can be tracked.`;
  results.appendChild(colHead([["Pos"], [""], ["Company"], ["Pts", "r"], ["Track", "c"]]));
  const list = el("ol", "table");
  for (const row of showing) {
    const item = el("li", "row");
    item.appendChild(el("span", "pos" + (row.rank > 99 ? " small" : ""), row.rank));
    item.appendChild(el("span", "mv"));
    const name = el("div", "co");
    name.appendChild(el("span", "co-name", row.name));
    const meta = el("span", "co-meta");
    pillarsLine(meta, row.ticker, row.pillars, row.region);
    name.appendChild(meta);
    item.appendChild(name);
    const pts = el("span", "pts", L.fmtPts(row.score));
    pts.setAttribute("aria-label", `Model score ${L.fmtScore(row.score)}`);
    item.appendChild(pts);
    item.appendChild(trackControl(row.ticker, row.name));
    list.appendChild(item);
  }
  results.appendChild(list);
  if (found.length > showing.length) {
    const wrap = el("div", "more");
    wrap.appendChild(button("btn",
      `Show ${Math.min(L.PAGE_SIZE, found.length - showing.length)} more`, () => {
        state.shown += L.PAGE_SIZE;
        renderAllList();
      }));
    results.appendChild(wrap);
  }
}

// ------------------------------------------------------------------------------- start

window.addEventListener("hashchange", () => {
  const before = state.view;
  if (L.viewFromHash(location.hash, before) !== before) state.flash = null;
  render();
  if (state.view !== before) window.scrollTo(0, 0);
});
// The skip link moves focus to the content of whichever view is showing. It must not change
// the hash, because the hash is the route.
$("skip").addEventListener("click", (event) => {
  event.preventDefault();
  const main = $("main");
  main.focus();
  if (main.scrollIntoView) main.scrollIntoView();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && Date.now() - state.fetchedAt > REFETCH_AFTER_MS) {
    refresh();
  }
});
// Another tab of this site changed the portfolio or the backup settings: show what is stored.
window.addEventListener("storage", (event) => {
  if (event.key !== null && event.key !== DOC_KEY && event.key !== BACKUP_KEY) return;
  state.pf = readDoc();
  state.backup.settings = readBackupSettings();
  syncDoc();
  render();
});
$("refresh").addEventListener("click", refresh);
state.pf = readDoc();
state.backup.settings = readBackupSettings();
render();
refresh();
