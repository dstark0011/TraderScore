// DOM and fetching. All text from data goes in with textContent, never innerHTML.
import * as L from "./logic.js";

const FILES = { latest: "latest.json", status: "status.json", portfolio: "portfolio.json",
  history: "portfolio_history.json", scores: "scores.json" };
const TIMEOUT_MS = 8000;
const REFETCH_AFTER_MS = 60000;
const SVG_NS = "http://www.w3.org/2000/svg";
const INDEX_NAMES = { sp500: "S&P 500", ftse100: "FTSE 100", ftse250: "FTSE 250",
  stoxx600: "STOXX Europe 600", nikkei225: "Nikkei 225", hsi: "Hang Seng",
  sti: "Straits Times", asx200: "S&P/ASX 200" };
const HINT_KEY = "traderscore.hint.dismissed";
const PENDING_KEY = "traderscore.pending";

const repo = L.repoFromLocation(location.hostname, location.pathname);
const state = {
  data: { latest: null, status: null, portfolio: null, history: null, scores: null },
  seen: { latest: false, status: false, portfolio: false, history: false, scores: false },
  failed: false, loading: false, fetchedAt: 0,
  openTop: null, openPosition: null, openClosed: null, range: "all", query: "",
  shown: L.PAGE_SIZE, scoresWanted: false, chartIndex: -1,
  view: L.viewFromHash(location.hash, "top"),
  folds: {},                            // which folds are open; survives re-rendering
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

function storeGet(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch (err) {
    return fallback;
  }
}

function storeSet(key, value) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch (err) {
    /* private mode or storage full: the page still works */
  }
}

function pendingList() {
  return L.cleanPending(storeGet(PENDING_KEY, []), Date.now());
}

function notePending(ticker, action) {
  storeSet(PENDING_KEY, L.addPending(storeGet(PENDING_KEY, []), ticker, action, Date.now()));
  window.setTimeout(render, 0);
}

function openPositions() {
  const pf = state.data.portfolio;
  return pf && Array.isArray(pf.open) ? pf.open.filter((p) => p && typeof p.ticker === "string") : [];
}

function openTickers() {
  return new Set(openPositions().map((p) => p.ticker));
}

function waiting(ticker, action) {
  return L.isPending(pendingList(), ticker, action, Date.now(), openTickers());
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
  const names = ["latest", "status", "portfolio", "history"];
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
  render();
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
  const { latest, portfolio, scores } = state.data;
  let title = "TraderScore";
  let subtitle = "Loading the table";
  if (view === "top") {
    if (latest) subtitle = "Table after " + L.fmtLongDay(latest.run_date);
    else if (state.seen.latest) subtitle = "No table yet";
  } else if (view === "portfolio") {
    title = "My \u00a3500s";
    subtitle = portfolio && portfolio.updated_at
      ? "Paper values after " + L.fmtDate(portfolio.updated_at) : "Simulated money only";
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
  if (state.failed) {
    box.appendChild(noticeNode("warn",
      "Could not load the data. Check your connection and refresh."));
  }
  if (view === "portfolio") {
    for (const notice of L.portfolioNotices(state.data.portfolio)) {
      box.appendChild(noticeNode(notice.kind, notice.text));
    }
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
  if (state.data.latest && view !== "portfolio" && !storeGet(HINT_KEY, false)) {
    const hint = noticeNode("hint", "Track opens GitHub. Press Create there and the \u00a3500 " +
      "paper position appears here in a few minutes.");
    const ok = el("button", "btn", "OK");
    ok.type = "button";
    ok.setAttribute("aria-label", "Dismiss this note");
    ok.addEventListener("click", () => {
      storeSet(HINT_KEY, true);
      state.hintGone = true;
      render();
    });
    if (!state.hintGone) {
      hint.appendChild(ok);
      box.appendChild(hint);
    }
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

function trackControl(ticker, name) {
  const link = el("a", "trk");
  if (openTickers().has(ticker)) {
    link.classList.add("on");
    link.href = "#portfolio";
    link.textContent = "\u00a3";
    link.setAttribute("aria-label", `Tracking ${name}. Open My \u00a3500s`);
  } else {
    external(link, L.issueUrl(repo.owner, repo.repo, "track", ticker));
    link.textContent = "+";
    link.setAttribute("aria-label", `Track ${name} with a simulated \u00a3500 (opens GitHub)`);
    link.addEventListener("click", () => notePending(ticker, "track"));
  }
  return link;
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
    "T trend (momentum). Arrows show places moved since the last run, N is new. \u00a3 marks a " +
    "company you are tracking with a simulated \u00a3500. Tap a name for the detail."));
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
  const button = el("button", "co");
  button.type = "button";
  button.setAttribute("aria-expanded", String(isOpen));
  button.setAttribute("aria-controls", detailId);
  button.appendChild(el("span", "co-name", row.name));
  const meta = el("span", "co-meta");
  if (waiting(row.ticker, "track")) meta.textContent = `${row.ticker} \u00b7 Waiting for GitHub`;
  else pillarsLine(meta, row.ticker, row.pillars);
  button.appendChild(meta);
  button.addEventListener("click", () => {
    state.openTop = isOpen ? null : row.ticker;      // only one row open at a time
    renderTop();
    const again = document.querySelector(`[aria-controls="${detailId}"]`);
    if (again) again.focus();
  });
  line.appendChild(button);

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
  if (openTickers().has(row.ticker)) {
    box.appendChild(el("p", "wait", "Tracking. See My \u00a3500s for its paper value."));
  } else if (waiting(row.ticker, "track")) {
    box.appendChild(el("p", "wait", "Waiting for GitHub. This can take a few minutes."));
  }
  const links = el("div", "links");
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
  const pf = state.data.portfolio;
  if (!state.seen.portfolio) return;
  const open = openPositions().slice().sort((a, b) =>
    (String(a.opened_at) < String(b.opened_at) ? 1 : -1));
  const closed = pf && Array.isArray(pf.closed) ? pf.closed.slice().reverse() : [];
  if (!pf || (!open.length && !closed.length)) {
    body.appendChild(el("p", "empty", "Nothing tracked yet. Use Track on any company to start " +
      "a simulated \u00a3500 position."));
    const go = el("a", "btn", "Go to the table");
    go.href = "#top";
    const wrap = el("div", "more");
    wrap.appendChild(go);
    body.appendChild(wrap);
    return;
  }

  const s = pf.summary || {};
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

  body.appendChild(chartBlock());

  // One grid for the heading and every row, so the two money columns are as wide as their
  // widest figure and stay lined up (style.css, .pf-grid).
  const openGrid = el("div", "pf-grid");
  openGrid.appendChild(colHead([[`Open \u00b7 ${open.length}`], ["Value", "r"], ["Profit", "r"]],
    "pf-head"));
  const list = el("ol", "table");
  for (const pos of open) list.appendChild(positionRow(pos));
  openGrid.appendChild(list);
  body.appendChild(openGrid);
  if (!open.length) body.appendChild(el("p", "legend", "No open positions."));

  if (closed.length) {
    const fold = foldNode("closed", `Closed positions \u00b7 ${closed.length}`);
    const inner = el("div", "fold-body flush pf-grid");
    inner.appendChild(colHead([["Company"], ["Proceeds", "r"], ["Profit", "r"]], "pf-head"));
    const rows = el("ol", "table");
    for (const pos of closed) rows.appendChild(closedRow(pos));
    inner.appendChild(rows);
    fold.appendChild(inner);
    body.appendChild(fold);
  }
  body.appendChild(el("p", "legend", "Paper values only. Dividends, dealing costs, spreads and " +
    "tax are not included. Currency changes are."));
  body.appendChild(el("p", "legend", "\u25b2 and + mark a profit, \u25bc and \u2212 a loss. " +
    "Each position starts as a simulated \u00a3500."));
}

function numCell(main, small, kind) {
  const cell = el("div", "num" + (kind ? " " + kind : ""), main);
  if (small) cell.appendChild(el("small", "", small));
  return cell;
}

function positionRow(pos) {
  const item = el("li");
  const line = el("div", "row pf-row");
  const isOpen = state.openPosition === pos.id;
  const detailId = "pf-detail-" + String(pos.open_issue);
  const button = el("button", "co");
  button.type = "button";
  button.setAttribute("aria-expanded", String(isOpen));
  button.setAttribute("aria-controls", detailId);
  button.appendChild(el("span", "co-name", pos.name));
  let meta = `${pos.ticker} \u00b7 since ${L.fmtShortDate(pos.opened_at)}`;
  if (waiting(pos.ticker, "untrack")) meta = `${pos.ticker} \u00b7 Waiting for GitHub`;
  else if (pos.price_state === "stale") meta = `${pos.ticker} \u00b7 no new price`;
  else if (pos.price_state === "suspect") meta = `${pos.ticker} \u00b7 price being checked`;
  button.appendChild(el("span", "co-meta", meta));
  button.addEventListener("click", () => {
    state.openPosition = isOpen ? null : pos.id;
    renderPortfolio();
    const again = document.querySelector(`[aria-controls="${detailId}"]`);
    if (again) again.focus();
  });
  line.appendChild(button);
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
  kv(facts, "Model rank today", pos.rank ? `${pos.rank} (score ${L.fmtScore(pos.score)})`
    : pos.in_universe === false ? "No longer in the lists" : "Not scored");
  box.appendChild(facts);
  box.appendChild(el("p", "sub", `Share price ${L.fmtMoney(pos.price_effect_gbp, true)}, ` +
    `currency ${L.fmtMoney(pos.fx_effect_gbp, true)}`));
  const notes = el("ul", "notes");
  if (pos.price_state === "stale") {
    notes.appendChild(el("li", "", pos.stale_runs >= 10
      ? "No price for 10 or more runs. The shares may be suspended or delisted. The last value is kept."
      : "No new price was available at the last run, so the last value is shown."));
  }
  if (pos.price_state === "suspect") {
    notes.appendChild(el("li", "", "The newest price moved more than threefold, so it is being " +
      "checked. The earlier value is shown until it is confirmed."));
  }
  if (Array.isArray(pos.splits) && pos.splits.length) {
    notes.appendChild(el("li", "", "Units and entry price were adjusted for a share split."));
  }
  if (notes.childNodes.length) box.appendChild(notes);
  if (waiting(pos.ticker, "untrack")) {
    box.appendChild(el("p", "wait", "Waiting for GitHub. This can take a few minutes."));
  }
  const links = el("div", "links");
  const stop = external(el("a", "btn", "Stop tracking"),
    L.issueUrl(repo.owner, repo.repo, "untrack", pos.ticker));
  stop.setAttribute("aria-label", `Stop tracking ${pos.name} (opens GitHub)`);
  stop.addEventListener("click", () => notePending(pos.ticker, "untrack"));
  links.appendChild(stop);
  links.appendChild(external(el("a", "btn", "Yahoo Finance"), L.yahooUrl(pos.ticker)));
  box.appendChild(links);
  item.appendChild(box);
  return item;
}

// A closed position opens like an open one, so the whole record can be read on a narrow screen.
function closedRow(pos) {
  const item = el("li");
  const line = el("div", "row pf-row");
  const key = String(pos.id || pos.close_issue);
  const isOpen = state.openClosed === key;
  const detailId = "pf-closed-" + String(pos.close_issue);
  const button = el("button", "co");
  button.type = "button";
  button.setAttribute("aria-expanded", String(isOpen));
  button.setAttribute("aria-controls", detailId);
  button.appendChild(el("span", "co-name", pos.name));
  button.appendChild(el("span", "co-meta",
    `${pos.ticker} \u00b7 ${L.fmtShortDate(pos.closed_at || pos.exit_price_date)}`));
  button.addEventListener("click", () => {
    state.openClosed = isOpen ? null : key;
    renderPortfolio();
    const again = document.querySelector(`[aria-controls="${detailId}"]`);
    if (again) again.focus();
  });
  line.appendChild(button);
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
  if (Array.isArray(pos.splits) && pos.splits.length) {
    const notes = el("ul", "notes");
    notes.appendChild(el("li", "", "Units and entry price were adjusted for a share split."));
    box.appendChild(notes);
  }
  item.appendChild(box);
  return item;
}

function chartBlock() {
  const wrap = el("div", "chart-wrap");
  const hist = state.data.history;
  const model = L.chartModel(hist && hist.rows, state.range);

  const ranges = el("div", "ranges");
  ranges.setAttribute("role", "group");
  ranges.setAttribute("aria-label", "Chart period");
  for (const [key, label, spoken] of [["1m", "1M", "1 month"], ["3m", "3M", "3 months"],
    ["all", "All", "All"]]) {
    const button = el("button", "btn", label);
    button.type = "button";
    button.setAttribute("aria-pressed", String(state.range === key));
    button.setAttribute("aria-label", spoken);
    button.addEventListener("click", () => {
      state.range = key;
      state.chartIndex = -1;
      renderPortfolio();
    });
    ranges.appendChild(button);
  }
  wrap.appendChild(ranges);

  const read = el("p", "chart-read");
  if (model.kind === "empty") {
    read.textContent = "The chart appears after the first valuation.";
    wrap.appendChild(read);
    return wrap;
  }

  const box = el("div", "chart-box");
  box.tabIndex = 0;
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Paper value chart. Left and right arrow keys read each day.");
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

  const base = model.note || "Solid line: total paper value. Dashed line: amount put in. " +
    "Tap or drag the chart for a day.";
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
    if (waiting(row.ticker, "track")) meta.textContent = `${row.ticker} \u00b7 Waiting for GitHub`;
    else pillarsLine(meta, row.ticker, row.pillars, row.region);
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
    const more = el("button", "btn", `Show ${Math.min(L.PAGE_SIZE, found.length - showing.length)} more`);
    more.type = "button";
    more.addEventListener("click", () => {
      state.shown += L.PAGE_SIZE;
      renderAllList();
    });
    wrap.appendChild(more);
    results.appendChild(wrap);
  }
}

// ------------------------------------------------------------------------------- start

window.addEventListener("hashchange", () => {
  const before = state.view;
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
$("refresh").addEventListener("click", refresh);
render();
refresh();
