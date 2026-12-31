// The paper-portfolio accounting in docs/logic.js: pure functions, no browser needed.
import test from "node:test";
import assert from "node:assert/strict";
import * as L from "../../docs/logic.js";

const NOW = Date.UTC(2026, 11, 31, 14, 2, 0);
const DAY = 86400000;
const COLUMNS = ["ticker", "name", "currency", "close", "date", "flag"];

// A prices file as the daily job writes it. rows: { TICKER: [currency, close, date?, flag?] }.
function file(rows, extra = {}) {
  return {
    schema: 1, run_date: "2026-12-31", generated_at: "2026-12-31T06:31:10Z",
    fx: { USD: [0.75, "2026-12-30"], JPY: [0.005, "2026-12-30"], EUR: [0.85, "2026-12-30"] },
    minor_units: { GBp: ["GBP", 100], GBX: ["GBP", 100], ZAc: ["ZAR", 100], ILA: ["ILS", 100] },
    columns: COLUMNS,
    rows: Object.entries(rows).map(([t, r]) =>
      [t, `${t} name`, r[0], r[1], r[2] || "2026-12-30", r[3] || ""]),
    splits_from: "2024-12-01", splits: {}, ...extra,
  };
}

const book = (rows, extra) => L.quoteBook(file(rows, extra));
const blank = () => L.emptyDoc("pf-test", NOW);
const pence = (x) => Math.round(x * 100);

function opened(rows, ticker, extra, now = NOW) {
  const got = L.trackPosition(blank(), book(rows, extra), ticker, now);
  assert.equal(got.ok, true, got.reason);
  return got;
}

function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ----------------------------------------------------------------------------- entry

test("a foreign-currency position: units, entry rate and an exact 500 pounds", () => {
  const { doc, position: p } = opened({ ABC: ["USD", 200] }, "ABC");
  assert.equal(p.units, 3.33333333);                    // 500 / (200 x 0.75), 8 decimals
  assert.equal(p.entry_price, 200);
  assert.equal(p.entry_fx, 0.75);
  assert.equal(p.entry_price_date, "2026-12-30");
  assert.equal(p.cost_gbp, 500);
  assert.equal(p.currency, "USD");
  assert.deepEqual([p.major, p.divisor], ["USD", 1]);
  assert.equal(p.opened_at, "2026-12-31T14:02:00Z");
  assert.equal(p.price_state, "ok");
  assert.equal(doc.rev, 1);
  assert.equal(doc.data_date, "2026-12-31");
  const f = L.positionFigures(p);
  assert.deepEqual(f, { pnl_gbp: 0, pnl_pct: 0, price_effect_gbp: 0, fx_effect_gbp: 0, value_gbp: 500 });
});

test("London pence: 12,345p gives 4.05022276 units, and GBP is not pence", () => {
  const { position: p } = opened({ "NXT.L": ["GBp", 12345] }, "NXT.L");
  assert.equal(p.units, 4.05022276);
  assert.deepEqual([p.major, p.divisor, p.entry_fx], ["GBP", 100, 1]);
  assert.equal(L.positionFigures(p).value_gbp, 500);
  const pounds = opened({ "XYZ.L": ["GBP", 123.45] }, "XYZ.L").position;
  assert.equal(pounds.units, 4.05022276);
  assert.deepEqual([pounds.major, pounds.divisor], ["GBP", 1]);
  const gbx = opened({ "OLD.L": ["GBX", 250] }, "OLD.L").position;
  assert.equal(gbx.units, 200);
});

test("a minor-unit currency that is not in the published table is not guessed at", () => {
  const b = book({ "NXT.L": ["GBp", 12345] }, { minor_units: {} });
  assert.equal(L.priceOf(b, "NXT.L").state, "no_fx");
  assert.deepEqual(L.trackPosition(blank(), b, "NXT.L", NOW), { ok: false, reason: "no_fx" });
});

test("the design example: closed at 220 and 0.74 gives 542.67, +50.00 and -7.33", () => {
  const { doc } = opened({ ABC: ["USD", 200] }, "ABC");
  const later = book({ ABC: ["USD", 220, "2026-12-30"] }, { fx: { USD: [0.74, "2026-12-30"] } });
  const got = L.untrackPosition(doc, later, doc.open[0].id, NOW + DAY);
  assert.equal(got.ok, true);
  assert.equal(got.usedMark, false);
  assert.equal(got.closed.proceeds_gbp, 542.67);
  assert.equal(got.closed.pnl_gbp, 42.67);
  assert.equal(got.closed.pnl_pct, 0.0853);
  assert.equal(got.closed.price_effect_gbp, 50);
  assert.equal(got.closed.fx_effect_gbp, -7.33);
  assert.equal(got.doc.open.length, 0);
  const c = got.doc.closed[0];
  assert.deepEqual([c.exit_price, c.exit_fx, c.exit_price_date, c.closed_at],
    [220, 0.74, "2026-12-30", "2027-01-01T14:02:00Z"]);
  assert.deepEqual([c.entry_price, c.entry_fx, c.entry_price_date, c.units],
    [200, 0.75, "2026-12-30", 3.33333333]);
});

test("the design example's totals add up as displayed", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  doc = L.untrackPosition(doc, book({ ABC: ["USD", 220] }, { fx: { USD: [0.74, "2026-12-30"] } }),
    doc.open[0].id, NOW).doc;
  doc = L.trackPosition(doc, book({ "NXT.L": ["GBp", 12345] }), "NXT.L", NOW).doc;
  doc = L.revalueDoc(doc, book({ "NXT.L": ["GBp", 12600] })).doc;
  const s = L.summarise(doc).summary;
  assert.deepEqual(s, { open_count: 1, closed_count: 1, contributed: 1000, open_value: 510.33,
    closed_proceeds: 542.67, total_value: 1053, pnl: 53, pnl_pct: 0.053, realised: 42.67,
    unrealised: 10.33 });
});

// ------------------------------------------------------------------- adding up, at scale

test("share-price and currency effects sum to the profit, to the penny, over random cases", () => {
  const rand = rng(1);
  for (let i = 0; i < 5000; i += 1) {
    const ccy = ["USD", "JPY", "EUR"][i % 3];
    const entry = 0.05 + rand() * (i % 7 === 0 ? 90000 : 400);
    const fx0 = 0.004 + rand() * 1.2;
    const b0 = book({ AAA: [ccy, entry] }, { fx: { [ccy]: [fx0, "2026-12-30"] } });
    const { doc } = L.trackPosition(blank(), b0, "AAA", NOW);
    const price = entry * (0.35 + rand() * 2.6);
    const fx1 = fx0 * (0.7 + rand() * 0.6);
    const b1 = book({ AAA: [ccy, price] }, { fx: { [ccy]: [fx1, "2026-12-30"] } });
    const open = L.summarise(L.revalueDoc(doc, b1).doc).open[0];
    assert.equal(pence(open.price_effect_gbp) + pence(open.fx_effect_gbp), pence(open.pnl_gbp));
    assert.equal(pence(open.value_gbp) - 50000, pence(open.pnl_gbp));
    const closed = L.untrackPosition(doc, b1, doc.open[0].id, NOW).closed;
    assert.equal(pence(closed.price_effect_gbp) + pence(closed.fx_effect_gbp), pence(closed.pnl_gbp));
    assert.equal(pence(closed.proceeds_gbp) - 50000, pence(closed.pnl_gbp));
    assert.equal(closed.proceeds_gbp, open.value_gbp);          // same price, same money
    for (const v of [open.value_gbp, open.pnl_gbp, open.price_effect_gbp, open.fx_effect_gbp]) {
      assert.equal(v, Math.round(v * 100) / 100);                // whole pence only
    }
  }
});

test("over random portfolios every displayed total is the exact sum of the rows", () => {
  const rand = rng(7);
  for (let round = 0; round < 200; round += 1) {
    let doc = blank();
    const names = Array.from({ length: 2 + Math.floor(rand() * 9) }, (_, i) => `T${i}`);
    const rows = Object.fromEntries(names.map((t) => [t, ["USD", 1 + rand() * 500]]));
    for (const t of names) doc = L.trackPosition(doc, book(rows), t, NOW).doc;
    const moved = Object.fromEntries(names.map((t) => [t, ["USD", rows[t][1] * (0.4 + rand() * 2)]]));
    const later = book(moved, { fx: { USD: [0.6 + rand() * 0.3, "2026-12-30"] } });
    for (const pos of doc.open.slice()) {
      if (rand() < 0.4) doc = L.untrackPosition(doc, later, pos.id, NOW).doc;
    }
    doc = L.revalueDoc(doc, later).doc;
    const v = L.summarise(doc);
    const s = v.summary;
    const sum = (list, key) => list.reduce((a, p) => a + pence(p[key]), 0);
    assert.equal(sum(v.open, "value_gbp"), pence(s.open_value));
    assert.equal(sum(v.closed, "proceeds_gbp"), pence(s.closed_proceeds));
    assert.equal(pence(s.open_value) + pence(s.closed_proceeds), pence(s.total_value));
    assert.equal(pence(s.total_value) - pence(s.contributed), pence(s.pnl));
    assert.equal(pence(s.realised) + pence(s.unrealised), pence(s.pnl));
    assert.equal(sum(v.open, "pnl_gbp") + sum(v.closed, "pnl_gbp"), pence(s.pnl));
    assert.equal(s.contributed, 500 * names.length);
    assert.equal(s.open_count + s.closed_count, names.length);
    assert.equal(L.validateDoc(doc).ok, true);
  }
});

test("nothing put in gives no percentage rather than a division by zero", () => {
  const s = L.summarise(blank()).summary;
  assert.equal(s.pnl_pct, null);
  assert.equal(s.total_value, 0);
});

// --------------------------------------------------------------- duplicates and re-tracking

test("tracking a company that is already open is refused and changes nothing", () => {
  const rows = { ABC: ["USD", 200] };
  const first = opened(rows, "ABC");
  const again = L.trackPosition(first.doc, book(rows), "ABC", NOW + 1000);
  assert.deepEqual(again, { ok: false, reason: "duplicate" });
  assert.equal(first.doc.open.length, 1);
  assert.match(L.trackRefusalText("duplicate", "ABC name"), /already being tracked/);
});

test("stop tracking, then track again: a new 500 pounds beside the kept result", () => {
  const rows = { ABC: ["USD", 200] };
  let doc = opened(rows, "ABC").doc;
  const firstId = doc.open[0].id;
  const up = book({ ABC: ["USD", 250] });
  doc = L.untrackPosition(doc, up, firstId, NOW + 1000).doc;
  assert.deepEqual(L.untrackPosition(doc, up, firstId, NOW + 2000), { ok: false, reason: "not_open" });
  const again = L.trackPosition(doc, up, "ABC", NOW + 3000);
  assert.equal(again.ok, true);
  assert.notEqual(again.position.id, firstId);
  assert.equal(again.position.entry_price, 250);
  assert.equal(again.position.units, 2.66666667);
  const s = L.summarise(again.doc).summary;
  assert.deepEqual([s.open_count, s.closed_count, s.contributed, s.realised, s.unrealised, s.pnl],
    [1, 1, 1000, 125, 0, 125]);
  assert.equal(again.doc.rev, 3);
});

test("two positions opened in the same millisecond still get different identities", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  doc = L.untrackPosition(doc, book({ ABC: ["USD", 200] }), doc.open[0].id, NOW).doc;
  doc = L.trackPosition(doc, book({ ABC: ["USD", 200] }), "ABC", NOW).doc;
  assert.notEqual(doc.open[0].id, doc.closed[0].id);
  assert.equal(L.validateDoc(doc).ok, true);
});

// ------------------------------------------------------------- missing, stale, suspect

test("a company with no published price keeps its last value and says so", () => {
  let doc = opened({ ABC: ["USD", 200], DEF: ["USD", 50] }, "ABC").doc;
  doc = L.revalueDoc(doc, book({ ABC: ["USD", 230], DEF: ["USD", 50] })).doc;
  const gone = L.revalueDoc(doc, book({ DEF: ["USD", 55] }, { run_date: "2027-01-05" }));
  assert.equal(gone.changed, true);
  const pos = gone.doc.open[0];
  assert.equal(pos.price_state, "no_price");
  assert.deepEqual([pos.price, pos.price_date], [230, "2026-12-30"]);
  assert.equal(L.summarise(gone.doc).open[0].value_gbp, 575);
  assert.match(L.priceStateText(pos, "2027-01-05"), /No price was published/);
  assert.doesNotMatch(L.priceStateText(pos, "2027-01-05"), /suspended/);
  assert.match(L.priceStateText(pos, "2027-02-15"), /may be suspended or delisted/);
  // It comes back: the state clears and the price moves on.
  const back = L.revalueDoc(gone.doc, book({ ABC: ["USD", 240, "2027-01-06"] },
    { run_date: "2027-01-07" })).doc.open[0];
  assert.deepEqual([back.price_state, back.price, back.price_date], ["ok", 240, "2027-01-06"]);
  assert.equal(L.priceStateText(back, "2027-01-07"), "");
});

test("no exchange rate, or a stale price, keeps the last value and blocks a new position", () => {
  const doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  const noRate = book({ ABC: ["USD", 999], NEW: ["USD", 5] }, { fx: {} });
  const a = L.revalueDoc(doc, noRate).doc.open[0];
  assert.deepEqual([a.price_state, a.price, a.fx], ["no_fx", 200, 0.75]);
  assert.deepEqual(L.trackPosition(doc, noRate, "NEW", NOW), { ok: false, reason: "no_fx" });
  const stale = book({ ABC: ["USD", 999, "2026-12-18", "stale"], NEW: ["USD", 5, "2026-12-18", "stale"] });
  const b = L.revalueDoc(doc, stale).doc.open[0];
  assert.deepEqual([b.price_state, b.price], ["stale", 200]);
  assert.deepEqual(L.trackPosition(doc, stale, "NEW", NOW), { ok: false, reason: "stale" });
  assert.deepEqual(L.trackPosition(doc, stale, "NOPE", NOW), { ok: false, reason: "no_price" });
});

test("a suspect price is not used for entry, for marking or for exit", () => {
  const doc = opened({ ABC: ["USD", 100] }, "ABC").doc;
  const bad = book({ ABC: ["USD", 301, "2026-12-31", "suspect"], NEW: ["USD", 5, "2026-12-31", "suspect"] });
  assert.deepEqual(L.trackPosition(doc, bad, "NEW", NOW), { ok: false, reason: "suspect" });
  assert.match(L.trackRefusalText("suspect", "New Co"), /looks wrong/);
  const marked = L.revalueDoc(doc, bad).doc;
  assert.deepEqual([marked.open[0].price_state, marked.open[0].price], ["suspect", 100]);
  assert.equal(L.summarise(marked).open[0].value_gbp, 500);
  const closed = L.untrackPosition(marked, bad, marked.open[0].id, NOW);
  assert.equal(closed.usedMark, true);
  assert.deepEqual([closed.closed.exit_price, closed.closed.proceeds_gbp], [100, 500]);
  assert.equal(closed.doc.closed[0].used_mark, true);
});

test("exactly three times the previous close is allowed: the server leaves it unflagged", () => {
  // The 3x comparison is made on the server (tests/test_quotes.py: 300.0 against 100.0 is not
  // flagged, 300.01 is). The page uses the flag as published and adds no rule of its own.
  const doc = opened({ ABC: ["USD", 100] }, "ABC").doc;
  const tripled = L.revalueDoc(doc, book({ ABC: ["USD", 300, "2026-12-31", ""] })).doc;
  assert.deepEqual([tripled.open[0].price_state, tripled.open[0].price], ["ok", 300]);
  assert.equal(L.summarise(tripled).open[0].value_gbp, 1500);
  const third = L.revalueDoc(doc, book({ ABC: ["USD", 100 / 3, "2026-12-31", ""] })).doc;
  assert.equal(third.open[0].price_state, "ok");
  assert.equal(L.trackPosition(blank(), book({ NEW: ["USD", 300, "2026-12-31", ""] }), "NEW", NOW).ok, true);
});

test("a flag the page does not know is treated as suspect, not as fine", () => {
  const b = book({ ABC: ["USD", 100, "2026-12-30", "halted"] });
  assert.equal(L.priceOf(b, "ABC").state, "suspect");
});

test("closing with no price at all uses the last stored value and records that", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  doc = L.revalueDoc(doc, book({ ABC: ["USD", 210] })).doc;
  const got = L.untrackPosition(doc, book({}), doc.open[0].id, NOW);
  assert.equal(got.usedMark, true);
  assert.equal(got.closed.exit_price, 210);
  assert.equal(got.closed.proceeds_gbp, 525);
  const offline = L.untrackPosition(doc, null, doc.open[0].id, NOW);
  assert.equal(offline.usedMark, true);
  assert.equal(offline.closed.proceeds_gbp, 525);
});

test("prices more than 10 days old do not open a position", () => {
  const b = book({ ABC: ["USD", 200] });                       // run_date 2026-12-31
  assert.equal(L.trackPosition(blank(), b, "ABC", Date.UTC(2027, 0, 10, 9)).ok, true);
  assert.deepEqual(L.trackPosition(blank(), b, "ABC", Date.UTC(2027, 0, 11, 9)),
    { ok: false, reason: "old_data" });
  assert.deepEqual(L.trackPosition(blank(), null, "ABC", NOW), { ok: false, reason: "no_data" });
});

test("a change of quote currency cannot be valued and keeps the last value", () => {
  const doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  const pos = L.revalueDoc(doc, book({ ABC: ["EUR", 180] })).doc.open[0];
  assert.deepEqual([pos.price_state, pos.price, pos.fx], ["no_price", 200, 0.75]);
});

test("an older prices file than the one already used is ignored", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  doc = L.revalueDoc(doc, book({ ABC: ["USD", 220, "2027-01-04"] }, { run_date: "2027-01-05" })).doc;
  const old = book({ ABC: ["USD", 150, "2026-12-30"], NEW: ["USD", 9] });          // 31 Dec file
  assert.equal(L.usableBook(doc, old), null);
  assert.deepEqual(L.revalueDoc(doc, old), { doc, changed: false });
  assert.deepEqual(L.trackPosition(doc, old, "NEW", Date.UTC(2027, 0, 5, 9)), { ok: false, reason: "no_data" });
  const closed = L.untrackPosition(doc, old, doc.open[0].id, NOW);
  assert.deepEqual([closed.usedMark, closed.closed.exit_price], [true, 220]);
});

test("revaluing with nothing new reports no change and returns the same document", () => {
  const doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  const same = L.revalueDoc(doc, book({ ABC: ["USD", 200] }));
  assert.equal(same.changed, false);
  assert.equal(same.doc, doc);
  assert.equal(L.revalueDoc(doc, null).changed, false);
});

// ------------------------------------------------------------------------------ splits

const SPLIT = { splits: { ABC: [["2027-02-08", 2]] } };

test("a 2-for-1 split doubles the units, halves the entry price and leaves the value alone", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  const after = book({ ABC: ["USD", 100, "2027-02-08"] }, { run_date: "2027-02-09", ...SPLIT });
  doc = L.revalueDoc(doc, after).doc;
  const pos = doc.open[0];
  assert.deepEqual([pos.units, pos.entry_price, pos.price], [6.66666666, 100, 100]);
  assert.deepEqual(pos.splits, [{ date: "2027-02-08", ratio: 2 }]);
  assert.equal(pos.splits_through, "2027-02-09");
  const f = L.positionFigures(pos);
  assert.deepEqual([f.value_gbp, f.pnl_gbp, f.price_effect_gbp, f.fx_effect_gbp], [500, 0, 0, 0]);
});

test("a split is applied once only, however often the same file is seen", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  const after = book({ ABC: ["USD", 100, "2027-02-08"] }, { run_date: "2027-02-09", ...SPLIT });
  doc = L.revalueDoc(doc, after).doc;
  const again = L.revalueDoc(doc, after);
  assert.equal(again.changed, false);
  let later = doc;
  for (let day = 10; day < 20; day += 1) {
    later = L.revalueDoc(later, book({ ABC: ["USD", 101, `2027-02-${day - 1}`] },
      { run_date: `2027-02-${day}`, ...SPLIT })).doc;
  }
  assert.equal(later.open[0].units, 6.66666666);
  assert.deepEqual(later.open[0].splits, [{ date: "2027-02-08", ratio: 2 }]);
});

test("a split already in the position's own record is not applied again, whatever its date says", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  doc = L.revalueDoc(doc, book({ ABC: ["USD", 100, "2027-02-08"] }, { run_date: "2027-02-09", ...SPLIT })).doc;
  const tampered = JSON.parse(JSON.stringify(doc));
  tampered.open[0].splits_through = "2026-12-31";               // as if the marker were lost
  const once = L.revalueDoc(tampered, book({ ABC: ["USD", 100, "2027-02-09"] },
    { run_date: "2027-02-10", ...SPLIT })).doc.open[0];
  assert.equal(once.units, 6.66666666);
  assert.equal(once.splits.length, 1);
});

test("a split found after a long gap is still applied, at valuation and at close", () => {
  // Opened 3 August at 200; 2-for-1 on 7 September; the app is next opened on 31 December.
  const august = Date.UTC(2026, 7, 4, 9);
  const start = L.trackPosition(L.emptyDoc("pf-gap", august),
    book({ ABC: ["USD", 200, "2026-08-03"] }, { run_date: "2026-08-04" }), "ABC", august).doc;
  const december = book({ ABC: ["USD", 100, "2026-12-30"] },
    { splits: { ABC: [["2026-09-07", 2]] } });
  const valued = L.revalueDoc(start, december).doc;
  assert.equal(L.summarise(valued).open[0].value_gbp, 500);     // not 250
  const closed = L.untrackPosition(start, december, start.open[0].id, NOW);
  assert.equal(closed.closed.proceeds_gbp, 500);
  assert.deepEqual(closed.closed.splits, [{ date: "2026-09-07", ratio: 2 }]);
  assert.equal(closed.closed.units, 6.66666666);
});

test("a split before the position was opened, or already in the entry file, is not applied", () => {
  const early = { splits: { ABC: [["2026-06-01", 4], ["2026-12-31", 2]] } };
  // The entry close is already restated for both, including the one dated on today's open bar.
  let doc = opened({ ABC: ["USD", 50] }, "ABC", early).doc;
  assert.equal(doc.open[0].splits_through, "2026-12-31");
  doc = L.revalueDoc(doc, book({ ABC: ["USD", 51, "2026-12-31"] }, { run_date: "2027-01-01", ...early })).doc;
  assert.deepEqual(doc.open[0].splits, []);
  assert.equal(doc.open[0].units, 13.33333333);
});

test("a consolidation (1-for-10) and two splits in one gap", () => {
  let doc = opened({ ABC: ["USD", 2] }, "ABC").doc;
  const b = book({ ABC: ["USD", 5, "2027-06-01"] },
    { run_date: "2027-06-02", splits: { ABC: [["2027-03-01", 0.1], ["2027-05-01", 4]] } });
  doc = L.revalueDoc(doc, b).doc;
  const pos = doc.open[0];
  assert.equal(pos.splits.length, 2);
  assert.ok(Math.abs(pos.units - 333.33333333 * 0.4) < 1e-6);
  assert.ok(Math.abs(pos.entry_price - 5) < 1e-9);
  assert.equal(L.positionFigures(pos).value_gbp, 500);
});

test("a gap longer than the published split list is flagged, not hidden", () => {
  const start = opened({ ABC: ["USD", 200] }, "ABC").doc;
  const far = book({ ABC: ["USD", 200, "2029-06-01"] }, { run_date: "2029-06-02", splits_from: "2027-05-01" });
  const pos = L.revalueDoc(start, far).doc.open[0];
  assert.equal(pos.split_gap, true);
  const near = book({ ABC: ["USD", 200, "2027-01-04"] }, { run_date: "2027-01-05" });
  assert.equal(L.revalueDoc(start, near).doc.open[0].split_gap, false);
});

// ----------------------------------------------------------------------- value history

test("one history point per published data date, however often the app is opened", () => {
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  assert.deepEqual(doc.history, []);
  let got = L.recordPoint(doc, "2026-12-31");
  assert.equal(got.changed, true);
  assert.deepEqual(got.doc.history, [["2026-12-31", 500, 500, 1]]);
  doc = got.doc;
  got = L.recordPoint(doc, "2026-12-31");                       // opened again the same day
  assert.equal(got.changed, false);
  assert.equal(got.doc, doc);
  // Days when the app is not opened have no point: the next one is three data dates later.
  doc = L.revalueDoc(doc, book({ ABC: ["USD", 220, "2027-01-05"] }, { run_date: "2027-01-06" })).doc;
  doc = L.recordPoint(doc, "2027-01-06").doc;
  assert.deepEqual(doc.history, [["2026-12-31", 500, 500, 1], ["2027-01-06", 550, 500, 1]]);
});

test("a later price on the same data date does not redraw that day's point", () => {
  let doc = L.recordPoint(opened({ ABC: ["USD", 200] }, "ABC").doc, "2026-12-31").doc;
  doc = L.revalueDoc(doc, book({ ABC: ["USD", 300] })).doc;     // a second run that day
  assert.equal(L.recordPoint(doc, "2026-12-31").changed, false);
  assert.deepEqual(doc.history, [["2026-12-31", 500, 500, 1]]);
});

test("track and stop tracking redraw the day's point so the chart is right from day one", () => {
  const rows = { ABC: ["USD", 200], DEF: ["USD", 50] };
  let doc = L.recordPoint(opened(rows, "ABC").doc, "2026-12-31", true).doc;
  doc = L.trackPosition(doc, book(rows), "DEF", NOW + 5000).doc;
  doc = L.recordPoint(doc, "2026-12-31", true).doc;
  assert.deepEqual(doc.history, [["2026-12-31", 1000, 1000, 2]]);
  doc = L.untrackPosition(doc, book(rows), doc.open[0].id, NOW + 9000).doc;
  doc = L.recordPoint(doc, "2026-12-31", true).doc;
  assert.deepEqual(doc.history, [["2026-12-31", 1000, 1000, 1]]);
  assert.equal(L.recordPoint(doc, "2026-12-31", true).changed, false);      // nothing new to write
});

test("nothing tracked, or a bad date, records nothing; points stay in date order", () => {
  assert.equal(L.recordPoint(blank(), "2026-12-31").changed, false);
  let doc = opened({ ABC: ["USD", 200] }, "ABC").doc;
  assert.equal(L.recordPoint(doc, "not a date").changed, false);
  assert.equal(L.recordPoint(doc, null).changed, false);
  doc = L.recordPoint(doc, "2027-01-03").doc;
  doc = L.recordPoint(doc, "2026-12-31").doc;
  assert.deepEqual(doc.history.map((r) => r[0]), ["2026-12-31", "2027-01-03"]);
  const model = L.chartModel(doc.history);
  assert.equal(model.kind, "line");
  assert.equal(model.points.length, 2);
});

test("the chart joins recorded days in date order and spaces them by the calendar", () => {
  const rows = [["2026-12-01", 500, 500, 1], ["2026-12-02", 505, 500, 1], ["2026-12-31", 530, 500, 1]];
  const m = L.chartModel(rows);
  assert.equal(m.valuePath.split("L").length, 3);               // three points, two segments
  const [a, b, c] = m.points.map((p) => p.x);
  assert.ok(b - a < (c - b) / 20);                              // the 29-day gap is drawn as one
  assert.match(m.summary, /on the 3 days recorded from 1 Dec 2026 to 31 Dec 2026/);
});

// ------------------------------------------------------------------- the stored document

function sample() {
  let doc = opened({ ABC: ["USD", 200], "NXT.L": ["GBp", 12345] }, "ABC").doc;
  doc = L.trackPosition(doc, book({ ABC: ["USD", 200], "NXT.L": ["GBp", 12345] }), "NXT.L", NOW + 1000).doc;
  doc = L.untrackPosition(doc, book({ ABC: ["USD", 220] }), doc.open[0].id, NOW + 2000).doc;
  return L.recordPoint(doc, "2026-12-31", true).doc;
}

function broken(change) {
  const copy = JSON.parse(JSON.stringify(sample()));
  change(copy);
  return L.validateDoc(copy);
}

test("a document survives being stored and read back unchanged", () => {
  const doc = sample();
  const text = L.serialiseDoc(doc);
  const back = L.parseDoc(text);
  assert.equal(back.ok, true);
  assert.deepEqual(back.doc, doc);
  assert.equal(L.serialiseDoc(back.doc), text);
  assert.deepEqual(Object.keys(back.doc),
    ["app", "schema", "id", "rev", "updated_at", "data_date", "open", "closed", "history"]);
  assert.equal(back.doc.schema, 1);
});

test("validation returns a fresh copy that holds only known fields", () => {
  const dirty = JSON.parse(JSON.stringify(sample()));
  dirty.token = "github_pat_SECRETSECRETSECRETSECRET";
  dirty.open[0].note = "<img src=x onerror=alert(1)>";
  dirty.closed[0].extra = { deep: true };
  const got = L.validateDoc(dirty);
  assert.equal(got.ok, true);
  assert.notEqual(got.doc, dirty);
  const text = JSON.stringify(got.doc);
  assert.ok(!text.includes("SECRET") && !text.includes("onerror") && !text.includes("deep"));
  assert.ok(!L.serialiseDoc(dirty).includes("github_pat_"));
});

test("things that are not a portfolio at all are refused", () => {
  for (const junk of [null, undefined, 5, "text", [], [1, 2], true, {}, { schema: 1 },
    { app: "other", schema: 1 }, { app: "traderscore" }, { app: "traderscore", schema: "1" },
    { app: "traderscore", schema: 1.5 }, { app: "traderscore", schema: 0 },
    { app: "traderscore", schema: -1 }]) {
    assert.equal(L.validateDoc(junk).ok, false, JSON.stringify(junk));
  }
  assert.equal(L.parseDoc("{not json").ok, false);
  assert.equal(L.parseDoc("").ok, false);
  assert.equal(L.parseDoc(12).ok, false);
  assert.equal(L.parseDoc("null").ok, false);
  assert.equal(L.parseDoc(" ".repeat(L.MAX_IMPORT_BYTES + 1)).ok, false);
});

test("an unknown, newer schema version is refused with a plain reason", () => {
  const got = broken((d) => { d.schema = 2; });
  assert.equal(got.ok, false);
  assert.match(got.error, /newer version/);
  assert.equal(broken((d) => { d.schema = 99; }).ok, false);
  // The migration hook passes the current version through untouched.
  assert.deepEqual(L.migrateDoc({ schema: 1, x: 1 }), { schema: 1, x: 1 });
  assert.equal(L.migrateDoc({ schema: 0 }), null);              // no step from a version 0
});

test("wrong types are refused, field by field", () => {
  const cases = [
    (d) => { d.open = "none"; }, (d) => { d.closed = {}; }, (d) => { d.history = null; },
    (d) => { d.id = 7; }, (d) => { d.id = "has spaces"; }, (d) => { d.id = ""; },
    (d) => { d.rev = "3"; }, (d) => { d.rev = -1; }, (d) => { d.rev = 1.5; },
    (d) => { d.updated_at = "yesterday"; }, (d) => { d.updated_at = "2026-13-45T00:00:00Z"; },
    (d) => { d.data_date = "31/12/2026"; }, (d) => { d.data_date = 20261231; },
    (d) => { d.open[0] = null; }, (d) => { d.open[0] = []; }, (d) => { d.open[0] = "NXT.L"; },
    (d) => { d.open[0].ticker = "nxt.l"; }, (d) => { d.open[0].ticker = "$(id)"; },
    (d) => { d.open[0].ticker = ["NXT.L"]; }, (d) => { d.open[0].name = 5; },
    (d) => { d.open[0].name = ""; }, (d) => { d.open[0].name = "x".repeat(201); },
    (d) => { d.open[0].currency = "pounds"; }, (d) => { d.open[0].major = "gbp"; },
    (d) => { d.open[0].divisor = 10; }, (d) => { d.open[0].divisor = "100"; },
    (d) => { d.open[0].units = "4.05"; }, (d) => { d.open[0].units = true; },
    (d) => { d.open[0].entry_price = null; }, (d) => { d.open[0].price = [1]; },
    (d) => { d.open[0].price_state = "great"; }, (d) => { d.open[0].price_date = "2026-02-30"; },
    (d) => { d.open[0].opened_at = "2026-12-31"; }, (d) => { d.open[0].splits = "none"; },
    (d) => { d.open[0].splits = [{ date: "2026-12-31", ratio: "2" }]; },
    (d) => { d.open[0].splits = [["2026-12-31", 2]]; },
    (d) => { d.open[0].splits_through = null; }, (d) => { delete d.open[0].fx; },
    (d) => { d.closed[0].closed_at = 5; }, (d) => { d.closed[0].used_mark = "no"; },
    (d) => { delete d.closed[0].exit_price; }, (d) => { d.closed[0].exit_fx = "0.74"; },
    (d) => { d.history = [["2026-12-31", "500", 500, 1]]; }, (d) => { d.history = [{}]; },
    (d) => { d.history = [["2026-12-31", 500, 500, 1.5]]; },
    (d) => { d.history = [["2026-12-31", 500, 500]]; },
  ];
  cases.forEach((change, i) => assert.equal(broken(change).ok, false, `case ${i}`));
});

test("huge, negative, zero and non-finite numbers are refused", () => {
  const cases = [
    (d) => { d.open[0].units = 1e13; }, (d) => { d.open[0].units = 0; },
    (d) => { d.open[0].units = -4; }, (d) => { d.open[0].price = 1e10; },
    (d) => { d.open[0].price = 0; }, (d) => { d.open[0].price = -1; },
    (d) => { d.open[0].entry_price = Number.MAX_VALUE; }, (d) => { d.open[0].fx = 1e5; },
    (d) => { d.open[0].entry_fx = 0; }, (d) => { d.open[0].cost_gbp = 5000000; },
    (d) => { d.open[0].cost_gbp = 0; }, (d) => { d.closed[0].exit_price = 1e300; },
    (d) => { d.closed[0].exit_fx = -0.74; }, (d) => { d.rev = 1e12; },
    (d) => { d.open[0].splits = [{ date: "2026-12-31", ratio: 0 }]; },
    (d) => { d.open[0].splits = [{ date: "2026-12-31", ratio: 1e9 }]; },
    (d) => { d.history = [["2026-12-31", 1e12, 500, 1]]; },
    (d) => { d.history = [["2026-12-31", -5, 500, 1]]; },
    (d) => { d.history = [["2026-12-31", 500, 500, 100000]]; },
  ];
  cases.forEach((change, i) => assert.equal(broken(change).ok, false, `case ${i}`));
  // NaN and Infinity cannot be written in JSON, but an object in memory can hold them.
  for (const value of [NaN, Infinity, -Infinity]) {
    for (const key of ["units", "price", "fx", "entry_price", "entry_fx"]) {
      const copy = JSON.parse(JSON.stringify(sample()));
      copy.open[0][key] = value;
      assert.equal(L.validateDoc(copy).ok, false, `${key} ${value}`);
    }
    const copy = JSON.parse(JSON.stringify(sample()));
    copy.history = [["2026-12-31", value, 500, 1]];
    assert.equal(L.validateDoc(copy).ok, false);
  }
  assert.equal(L.parseDoc(L.serialiseDoc(sample()).replace('"units":', '"units":1e400,"x":')).ok, false);
});

test("prototype-pollution keys are refused wherever they appear", () => {
  const text = L.serialiseDoc(sample());
  const tries = [
    text.replace('{"app"', '{"__proto__":{"polluted":true},"app"'),
    text.replace('"open":[{', '"open":[{"__proto__":{"polluted":true},'),
    text.replace('"open":[{', '"open":[{"constructor":{"prototype":{"polluted":true}},'),
    text.replace('"history":[', '"prototype":{"polluted":true},"history":['),
    text.replace('"splits":[]', '"splits":[{"date":"2026-12-31","ratio":2,"__proto__":{"x":1}}]'),
  ];
  for (const attempt of tries) {
    assert.notEqual(attempt, text);
    const got = L.parseDoc(attempt);
    assert.equal(got.ok, false);
    assert.match(got.error, /not allowed/);
  }
  assert.equal({}.polluted, undefined);
  assert.equal(Object.prototype.polluted, undefined);
  // A ticker or an identity spelt like one is refused by its own pattern.
  assert.equal(broken((d) => { d.open[0].ticker = "__proto__"; }).ok, false);
  assert.equal(broken((d) => { d.id = "__proto__"; }).ok, false);
  // Deeply nested junk does not hang or overflow.
  let deep = {};
  for (let i = 0; i < 5000; i += 1) deep = { a: deep };
  assert.equal(L.validateDoc({ app: "traderscore", schema: 1, junk: deep }).ok, false);
});

test("a document that contradicts itself is refused, not half loaded", () => {
  assert.equal(broken((d) => { d.open.push(JSON.parse(JSON.stringify(d.open[0]))); }).ok, false);
  assert.equal(broken((d) => { d.closed[0].id = d.open[0].id; }).ok, false);
  assert.equal(broken((d) => {
    const twin = JSON.parse(JSON.stringify(d.open[0]));
    twin.id = "another";
    d.open.push(twin);                                          // same company open twice
  }).ok, false);
  assert.equal(broken((d) => { d.open = new Array(L.MAX_OPEN + 1).fill(d.open[0]); }).ok, false);
  assert.equal(broken((d) => { d.history = new Array(L.MAX_HISTORY + 1).fill(["2026-12-31", 1, 1, 1]); }).ok, false);
  const dupes = broken((d) => { d.history = [["2026-12-31", 1, 500, 1], ["2026-12-30", 3, 500, 1], ["2026-12-31", 2, 500, 1]]; });
  assert.equal(dupes.ok, true);                                 // repeated dates collapse, in order
  assert.deepEqual(dupes.doc.history, [["2026-12-30", 3, 500, 1], ["2026-12-31", 2, 500, 1]]);
});

test("serialising refuses a damaged document instead of storing it", () => {
  const bad = JSON.parse(JSON.stringify(sample()));
  bad.open[0].units = NaN;
  assert.throws(() => L.serialiseDoc(bad));
});

test("what a document holds, for the question before it replaces the phone's copy", () => {
  const info = L.describeDoc(sample());
  assert.deepEqual(info, { open: 1, closed: 1, first: "2026-12-31", changed: "2026-12-31",
    put_in: 1000, tickers: ["NXT.L"] });
  assert.equal(L.describeText(info),
    "1 open position and 1 closed position, first tracked 31 Dec 2026, last changed 31 Dec 2026");
  assert.equal(L.describeText(L.describeDoc(blank())), "no positions");
  assert.equal(L.isEmptyDoc(blank()), true);
  assert.equal(L.isEmptyDoc(null), true);
  assert.equal(L.isEmptyDoc(sample()), false);
});

// --------------------------------------------------------------------- the prices file

test("the prices file is checked row by row and bad rows are left out", () => {
  const f = file({ ABC: ["USD", 200] });
  f.rows.push(["bad ticker", "x", "USD", 5, "2026-12-30", ""], ["NEG", "x", "USD", -5, "2026-12-30", ""],
    ["NAN", "x", "USD", null, "2026-12-30", ""], ["DAY", "x", "USD", 5, "30 Dec", ""],
    ["CCY", "x", "dollars", 5, "2026-12-30", ""], "junk", null, ["__proto__", "x", "USD", 5, "2026-12-30", ""]);
  f.fx.XXX = [-1, "2026-12-30"];
  f.fx.YYY = "0.5";
  f.fx.__proto__ = [1, "2026-12-30"];
  f.splits = { ABC: [["2026-09-07", 2], ["2026-09-08", 1], ["bad", 2], ["2026-09-09", -2], "x"],
    "bad ticker": [["2026-09-07", 2]], DEF: "none" };
  const b = L.quoteBook(f);
  assert.deepEqual([...b.rows.keys()], ["ABC"]);
  assert.deepEqual([...b.fx.keys()].sort(), ["EUR", "GBP", "JPY", "USD"]);
  assert.deepEqual([...b.splits.entries()], [["ABC", [{ date: "2026-09-07", ratio: 2 }]]]);
  assert.equal(b.runDate, "2026-12-31");
  for (const junk of [null, [], "x", {}, { schema: 2, rows: [], run_date: "2026-12-31" },
    { schema: 1, rows: "none", run_date: "2026-12-31" }, { schema: 1, rows: [], run_date: "today" },
    { schema: 1, rows: [], run_date: "2026-12-31", columns: ["ticker"] }]) {
    assert.equal(L.quoteBook(junk), null);
  }
});

// -------------------------------------------------------------------------- backup due

const settings = (last) => ({ schema: 1, repo: "dstark0011/ts-backup",
  token: "github_pat_" + "A".repeat(40), last_success: last, last_attempt: last, last_result: last ? "ok" : null });
const ago = (ms) => new Date(NOW - ms).toISOString().replace(/\.\d{3}Z$/, "Z");

test("a backup is due when there has never been one and a token is set", () => {
  assert.equal(L.backupDue(settings(null), NOW), true);
  assert.equal(L.backupDue(null, NOW), false);                  // no token: nothing to do
  assert.equal(L.backupDue({ ...settings(null), token: "" }, NOW), false);
  assert.equal(L.backupDue({ ...settings(null), repo: "" }, NOW), false);
});

test("not due at 6 days, due at exactly 7 days and after", () => {
  assert.equal(L.backupDue(settings(ago(3 * DAY)), NOW), false);
  assert.equal(L.backupDue(settings(ago(6 * DAY)), NOW), false);
  assert.equal(L.backupDue(settings(ago(7 * DAY - 1000)), NOW), false);
  assert.equal(L.backupDue(settings(ago(7 * DAY)), NOW), true);
  assert.equal(L.backupDue(settings(ago(8 * DAY)), NOW), true);
  assert.equal(L.backupDue(settings(ago(400 * DAY)), NOW), true);
});

test("a clock moved backwards does not postpone the backup", () => {
  assert.equal(L.backupDue(settings(ago(-DAY)), NOW), true);    // last backup is 'tomorrow'
  assert.equal(L.backupDue(settings(ago(-365 * DAY)), NOW), true);
  assert.equal(L.backupDue(settings("garbage"), NOW), true);
  assert.equal(L.backupDue(settings(ago(DAY)), NaN), false);
});

test("backup settings read from storage are checked too", () => {
  const good = settings("2026-12-24T09:00:00Z");
  assert.deepEqual(L.cleanBackupSettings(good), good);
  assert.equal(L.cleanBackupSettings(null), null);
  assert.equal(L.cleanBackupSettings({ ...good, schema: 2 }), null);
  assert.equal(L.cleanBackupSettings({ ...good, repo: "https://evil.example/x" }), null);
  assert.equal(L.cleanBackupSettings({ ...good, token: "abc def\r\nX-Evil: 1" + "A".repeat(30) }), null);
  assert.equal(L.cleanBackupSettings({ ...good, token: 12345 }), null);
  const odd = L.cleanBackupSettings({ ...good, last_success: "soon", last_result: "<b>", extra: 1 });
  assert.deepEqual([odd.last_success, odd.last_result, odd.extra], [null, null, undefined]);
});

test("repo names and tokens are held to a strict shape", () => {
  assert.deepEqual(L.parseRepo(" dstark0011/ts-backup "), { owner: "dstark0011", name: "ts-backup" });
  assert.deepEqual(L.parseRepo("a/b.c_d"), { owner: "a", name: "b.c_d" });
  for (const bad of ["", "name-only", "a/b/c", "a/../b", "a/..", "a/.", "-a/b", "a-/b", "a b/c",
    "a/b?x=1", "a/b#c", "https://github.com/a/b", "a/b%2Fc", "a\\b", "../a/b", "a/b\nc", "a/b c", null, undefined,
    "x".repeat(40) + "/r"]) {
    assert.equal(L.parseRepo(bad), null, String(bad));
  }
  assert.equal(L.isTokenShaped("github_pat_" + "A1b2".repeat(20)), true);
  assert.equal(L.isTokenShaped("ghp_" + "a".repeat(36)), true);
  for (const bad of ["", "short", "has space " + "a".repeat(30), "a".repeat(30) + "\n", "a".repeat(300),
    "tok\u00e9n" + "a".repeat(30), null, 5]) {
    assert.equal(L.isTokenShaped(bad), false, String(bad));
  }
});

test("an automatic backup never replaces a different, later or fuller portfolio", () => {
  const local = sample();
  assert.equal(L.backupGuard(local, null), "ok");
  assert.equal(L.backupGuard(local, JSON.parse(JSON.stringify(local))), "ok");
  assert.equal(L.backupGuard(local, { ...local, rev: local.rev - 1 }), "ok");
  assert.equal(L.backupGuard(local, { ...local, rev: local.rev + 1 }), "newer");
  assert.equal(L.backupGuard(local, { ...local, id: "pf-other" }), "different");
  assert.equal(L.backupGuard(local, { ...blank(), id: "pf-other" }), "ok");     // an empty one may go
  assert.equal(L.backupGuard({ ...blank(), id: local.id }, local), "empty");
  assert.equal(L.backupGuard(blank(), local), "empty");
});

test("every refusal and failure has plain words, none of them the forbidden ones", () => {
  for (const code of ["ok", "bad_token", "no_access", "read_only", "public", "conflict", "offline",
    "rate", "server", "missing", "bad_file", "different", "newer", "empty", "bad_repo", "bad_form"]) {
    assert.ok(L.backupText(code).length > 8, code);
    assert.notEqual(L.backupText(code), L.backupText("unknown-code"));
  }
  assert.match(L.backupText("public"), /must be private/);
  for (const reason of ["duplicate", "full", "no_data", "old_data", "no_price", "stale", "suspect", "no_fx"]) {
    assert.ok(L.trackRefusalText(reason, "X Co").startsWith("X Co "));
  }
});
