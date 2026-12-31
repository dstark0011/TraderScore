// The GitHub backup in docs/backup.js. `fetch` is replaced by a recorder, so every request
// the page would make can be inspected: where it goes, and where the token appears.
import test from "node:test";
import assert from "node:assert/strict";
import * as L from "../../docs/logic.js";
import * as B from "../../docs/backup.js";

const NOW = Date.UTC(2026, 11, 31, 14, 2, 0);
const TOKEN = "github_pat_11SECRETsecret0000_zzzzYYYYxxxxWWWW1234567890abcdef";
const SETTINGS = { schema: 1, repo: "dstark0011/ts-backup", token: TOKEN, last_success: null,
  last_attempt: null, last_result: null };
const REPO_URL = "https://api.github.com/repos/dstark0011/ts-backup";
const FILE_URL = REPO_URL + "/contents/traderscore-portfolio.json";

function sampleDoc(id = "pf-test", tickers = ["ABC"]) {
  const book = L.quoteBook({ schema: 1, run_date: "2026-12-31", fx: { USD: [0.75, "2026-12-30"] },
    minor_units: {}, columns: ["ticker", "name", "currency", "close", "date", "flag"],
    rows: tickers.map((t) => [t, `${t} \u00a3 name`, "USD", 200, "2026-12-30", ""]), splits: {} });
  let doc = L.emptyDoc(id, NOW);
  for (const t of tickers) doc = L.trackPosition(doc, book, t, NOW).doc;
  return doc;
}

const b64 = (text) => Buffer.from(text, "utf8").toString("base64");
const reply = (status, body, headers = {}) => ({ status, ok: status >= 200 && status < 300,
  headers: { get: (name) => headers[name.toLowerCase()] ?? null },
  json: async () => { if (body === undefined) throw new Error("no body"); return body; } });
const PRIVATE = reply(200, { private: true, permissions: { push: true, pull: true } });
const fileReply = (doc, sha = "sha-1") => reply(200, { sha, encoding: "base64",
  content: b64(L.serialiseDoc(doc, true)).replace(/(.{60})/g, "$1\n") });

// A fake fetch. `script` is a list of replies (or functions, or Errors) used in order.
function recorder(script) {
  const calls = [];
  const queue = [...script];
  const fetchFn = async (url, init) => {
    calls.push({ url, init });
    const next = queue.shift();
    if (next === undefined) throw new Error("unexpected request to " + url);
    if (next instanceof Error) throw next;
    return typeof next === "function" ? next(url, init) : next;
  };
  return { fetchFn, calls };
}

// The rule the whole design rests on: the token is in the Authorization header of a request
// to api.github.com, and nowhere else at all.
function assertTokenOnlyInHeader(calls) {
  assert.ok(calls.length > 0);
  for (const { url, init } of calls) {
    const parsed = new URL(url);
    assert.equal(parsed.origin, "https://api.github.com");
    assert.equal(parsed.search, "");
    assert.equal(parsed.username + parsed.password + parsed.hash, "");
    assert.ok(!url.includes(TOKEN) && !url.includes("SECRET"));
    assert.equal(init.headers.Authorization, "Bearer " + TOKEN);
    for (const [name, value] of Object.entries(init.headers)) {
      if (name !== "Authorization") assert.ok(!String(value).includes(TOKEN), name);
    }
    assert.ok(!String(init.body ?? "").includes(TOKEN));
    if (init.body) {
      const body = JSON.parse(init.body);
      assert.ok(!Buffer.from(body.content, "base64").toString("utf8").includes(TOKEN));
      assert.ok(!body.message.includes(TOKEN));
    }
    assert.equal(init.credentials, "omit");
    assert.equal(init.redirect, "error");
    assert.equal(init.cache, "no-store");
    assert.equal(init.referrerPolicy, "no-referrer");
  }
}

// -------------------------------------------------------------------------- the check

test("the check before saving is one read of the repo, with the token only in the header", async () => {
  const { fetchFn, calls } = recorder([PRIVATE]);
  const got = await B.checkRepo(fetchFn, SETTINGS);
  assert.deepEqual(got, { ok: true, code: "ok", status: 200 });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, REPO_URL);
  assert.equal(calls[0].init.method, "GET");
  assert.equal(calls[0].init.body, undefined);
  assert.deepEqual(Object.keys(calls[0].init.headers).sort(),
    ["Accept", "Authorization", "X-GitHub-Api-Version"]);
  assertTokenOnlyInHeader(calls);
});

test("a public repo is refused", async () => {
  for (const body of [{ private: false }, { private: "true" }, { visibility: "private" }, {}]) {
    const { fetchFn, calls } = recorder([reply(200, body)]);
    const got = await B.checkRepo(fetchFn, SETTINGS);
    assert.deepEqual(got, { ok: false, code: "public", status: 200 }, JSON.stringify(body));
    assert.equal(calls.length, 1);
  }
  assert.match(L.backupText("public"), /public.*must be private/s);
});

test("a public repo stops a backup before anything is read or written", async () => {
  const { fetchFn, calls } = recorder([reply(200, { private: false })]);
  const got = await B.writeBackup(fetchFn, SETTINGS, sampleDoc(), { day: "2026-12-31T14:02:00Z" });
  assert.equal(got.code, "public");
  assert.equal(calls.length, 1);                                // no GET of the file, no PUT
  assert.ok(calls.every((c) => c.init.method === "GET"));
});

test("a read-only token is refused before saving", async () => {
  const { fetchFn } = recorder([reply(200, { private: true, permissions: { push: false, pull: true } })]);
  assert.equal((await B.checkRepo(fetchFn, SETTINGS)).code, "read_only");
});

test("wrong token, no access, rate limit, server error and offline each have their own answer", async () => {
  const cases = [
    [reply(401, { message: "Bad credentials" }), "bad_token"],
    [reply(403, { message: "Resource not accessible" }), "no_access"],
    [reply(404, { message: "Not Found" }), "no_access"],
    [reply(403, { message: "rate limit" }, { "x-ratelimit-remaining": "0" }), "rate"],
    [reply(429, {}), "rate"],
    [reply(500, undefined), "server"],
    [reply(200, undefined), "server"],
    [new TypeError("Failed to fetch"), "offline"],
  ];
  for (const [answer, code] of cases) {
    const { fetchFn, calls } = recorder([answer]);
    const got = await B.checkRepo(fetchFn, SETTINGS);
    assert.equal(got.ok, false);
    assert.equal(got.code, code);
    assertTokenOnlyInHeader(calls);
    assert.ok(!JSON.stringify(got).includes(TOKEN));
  }
});

test("a malformed repo name or token makes no request at all", async () => {
  for (const settings of [{ ...SETTINGS, repo: "a/b/../../user" }, { ...SETTINGS, repo: "evil.example/x?y" },
    { ...SETTINGS, repo: "" }, { ...SETTINGS, token: "abc\r\nHost: evil.example" + "a".repeat(30) },
    { ...SETTINGS, token: "" }, { ...SETTINGS, token: null }, null]) {
    for (const run of [B.checkRepo, B.readBackup, B.fetchBackup,
      (f, s) => B.writeBackup(f, s, sampleDoc(), {})]) {
      const { fetchFn, calls } = recorder([]);
      const got = await run(fetchFn, settings);
      assert.equal(got.ok, false);
      assert.ok(["bad_repo", "bad_form"].includes(got.code));
      assert.equal(calls.length, 0);
    }
  }
});

// -------------------------------------------------------------------------- the backup

test("first backup: check, GET (404), then PUT without a sha", async () => {
  const doc = sampleDoc();
  const { fetchFn, calls } = recorder([PRIVATE, reply(404, { message: "Not Found" }),
    reply(201, { content: { sha: "new" } })]);
  const got = await B.writeBackup(fetchFn, SETTINGS, doc, { day: "2026-12-31T14:02:00Z" });
  assert.deepEqual(got, { ok: true, code: "ok", status: 201 });
  assert.deepEqual(calls.map((c) => [c.init.method, c.url]),
    [["GET", REPO_URL], ["GET", FILE_URL], ["PUT", FILE_URL]]);
  const body = JSON.parse(calls[2].init.body);
  assert.deepEqual(Object.keys(body).sort(), ["content", "message"]);
  assert.equal(body.message, "TraderScore backup 2026-12-31");
  assert.equal(calls[2].init.headers["Content-Type"], "application/json");
  // What is written is exactly the portfolio, readable again, pound signs and all.
  const written = L.parseDoc(Buffer.from(body.content, "base64").toString("utf8"));
  assert.equal(written.ok, true);
  assert.deepEqual(written.doc, doc);
  assert.equal(written.doc.open[0].name, "ABC \u00a3 name");
  assertTokenOnlyInHeader(calls);
});

test("later backup: the PUT carries the sha from the GET", async () => {
  const doc = sampleDoc();
  const { fetchFn, calls } = recorder([PRIVATE, fileReply(doc, "abc123"), reply(200, {})]);
  const got = await B.writeBackup(fetchFn, SETTINGS, doc, { day: "2027-01-07T09:00:00Z" });
  assert.equal(got.ok, true);
  assert.equal(JSON.parse(calls[2].init.body).sha, "abc123");
  assertTokenOnlyInHeader(calls);
});

test("a 409 conflict refetches the sha and retries once, then succeeds", async () => {
  const doc = sampleDoc();
  const { fetchFn, calls } = recorder([PRIVATE, fileReply(doc, "old"), reply(409, { message: "conflict" }),
    fileReply(doc, "fresh"), reply(200, {})]);
  const got = await B.writeBackup(fetchFn, SETTINGS, doc, { day: "2026-12-31T14:02:00Z" });
  assert.equal(got.ok, true);
  assert.deepEqual(calls.map((c) => c.init.method), ["GET", "GET", "PUT", "GET", "PUT"]);
  assert.equal(JSON.parse(calls[2].init.body).sha, "old");
  assert.equal(JSON.parse(calls[4].init.body).sha, "fresh");
  assertTokenOnlyInHeader(calls);
});

test("a second conflict gives up: one retry only", async () => {
  const doc = sampleDoc();
  const { fetchFn, calls } = recorder([PRIVATE, fileReply(doc, "a"), reply(409, {}),
    fileReply(doc, "b"), reply(409, {})]);
  const got = await B.writeBackup(fetchFn, SETTINGS, doc, {});
  assert.deepEqual(got, { ok: false, code: "conflict", status: 409 });
  assert.equal(calls.length, 5);
});

test("a failure part-way reports itself and sends nothing further", async () => {
  const doc = sampleDoc();
  for (const [script, code, count] of [
    [[PRIVATE, reply(401, {})], "bad_token", 2],
    [[PRIVATE, reply(404, {}), reply(403, {})], "no_access", 3],
    [[PRIVATE, reply(404, {}), new TypeError("offline")], "offline", 3],
    [[new TypeError("offline")], "offline", 1],
    [[reply(404, {})], "no_access", 1],
    [[PRIVATE, reply(404, {}), reply(500, {})], "server", 3],
  ]) {
    const { fetchFn, calls } = recorder(script);
    const got = await B.writeBackup(fetchFn, SETTINGS, doc, {});
    assert.equal(got.ok, false);
    assert.equal(got.code, code);
    assert.equal(calls.length, count);
    assertTokenOnlyInHeader(calls);
  }
});

test("an automatic backup leaves a different, later or fuller backup alone", async () => {
  const local = sampleDoc("pf-phone", ["ABC"]);
  const other = sampleDoc("pf-other", ["ABC", "DEF", "GHI"]);
  const later = { ...JSON.parse(JSON.stringify(local)), rev: local.rev + 5 };
  const empty = L.emptyDoc("pf-phone", NOW);
  for (const [mine, remote, code] of [[local, other, "different"], [local, later, "newer"],
    [empty, local, "empty"]]) {
    const { fetchFn, calls } = recorder([PRIVATE, fileReply(remote)]);
    const got = await B.writeBackup(fetchFn, SETTINGS, mine, {});
    assert.equal(got.code, code);
    assert.ok(calls.every((c) => c.init.method === "GET"));     // nothing was written
  }
  // A file that cannot be read as a portfolio is not overwritten automatically either.
  const { fetchFn, calls } = recorder([PRIVATE, reply(200, { sha: "x", content: b64("not json") })]);
  assert.equal((await B.writeBackup(fetchFn, SETTINGS, local, {})).code, "bad_file");
  assert.equal(calls.length, 2);
});

test("Back up now, once confirmed, replaces whatever is there", async () => {
  const local = sampleDoc("pf-phone", ["ABC"]);
  const other = sampleDoc("pf-other", ["ABC", "DEF"]);
  const { fetchFn, calls } = recorder([PRIVATE, fileReply(other, "theirs"), reply(200, {})]);
  const got = await B.writeBackup(fetchFn, SETTINGS, local, { force: true });
  assert.equal(got.ok, true);
  assert.equal(JSON.parse(calls[2].init.body).sha, "theirs");
});

test("a damaged document is never sent", async () => {
  const bad = JSON.parse(JSON.stringify(sampleDoc()));
  bad.open[0].units = -1;
  const { fetchFn, calls } = recorder([]);
  assert.equal((await B.writeBackup(fetchFn, SETTINGS, bad, {})).code, "bad_file");
  assert.equal(calls.length, 0);
});

test("the backup holds the portfolio's own fields only, whatever else was on the object", async () => {
  const doc = { ...sampleDoc(), token: TOKEN, settings: SETTINGS };
  const { fetchFn, calls } = recorder([PRIVATE, reply(404, {}), reply(201, {})]);
  assert.equal((await B.writeBackup(fetchFn, SETTINGS, doc, {})).ok, true);
  const text = Buffer.from(JSON.parse(calls[2].init.body).content, "base64").toString("utf8");
  assert.ok(!text.includes(TOKEN) && !text.includes("settings") && !text.includes("ts-backup"));
  assertTokenOnlyInHeader(calls);
});

// ------------------------------------------------------------------------- the restore

test("restore reads the file back and validates it", async () => {
  const doc = sampleDoc("pf-phone", ["ABC", "DEF"]);
  const { fetchFn, calls } = recorder([fileReply(doc)]);
  const got = await B.fetchBackup(fetchFn, SETTINGS);
  assert.equal(got.ok, true);
  assert.deepEqual(got.doc, doc);
  assert.deepEqual(calls.map((c) => [c.init.method, c.url]), [["GET", FILE_URL]]);
  assertTokenOnlyInHeader(calls);
});

test("restore refuses a missing, unreadable or hostile file", async () => {
  const hostile = L.serialiseDoc(sampleDoc()).replace('{"app"', '{"__proto__":{"x":1},"app"');
  const cases = [
    [reply(404, {}), "missing"],
    [reply(200, { sha: "x", content: b64("{}") }), "bad_file"],
    [reply(200, { sha: "x", content: "%%% not base64 %%%" }), "bad_file"],
    [reply(200, { sha: "x", content: b64(hostile) }), "bad_file"],
    [reply(200, { sha: "x", content: b64(L.serialiseDoc(sampleDoc()).replace('"schema":1', '"schema":7')) }), "bad_file"],
    [reply(200, { sha: "x", content: Buffer.from([0xff, 0xfe, 0x00]).toString("base64") }), "bad_file"],
    [reply(200, { content: b64("{}") }), "server"],
    [reply(200, [{ name: "a-folder-listing" }]), "server"],
    [reply(401, {}), "bad_token"],
    [new TypeError("offline"), "offline"],
  ];
  for (const [answer, code] of cases) {
    const { fetchFn } = recorder([answer]);
    const got = await B.fetchBackup(fetchFn, SETTINGS);
    assert.equal(got.ok, false);
    assert.equal(got.code, code);
    assert.equal(got.doc, undefined);
  }
  assert.equal({}.x, undefined);
});

test("only api.github.com is ever asked, across every operation", async () => {
  const doc = sampleDoc();
  const hosts = new Set();
  const fetchFn = async (url, init) => {
    hosts.add(new URL(url).host);
    assert.equal(init.headers.Authorization, "Bearer " + TOKEN);
    if (init.method === "PUT") return reply(201, {});
    return url.endsWith(".json") ? fileReply(doc) : PRIVATE;
  };
  await B.checkRepo(fetchFn, SETTINGS);
  await B.readBackup(fetchFn, SETTINGS);
  await B.fetchBackup(fetchFn, SETTINGS);
  await B.writeBackup(fetchFn, SETTINGS, doc, {});
  await B.writeBackup(fetchFn, SETTINGS, doc, { force: true });
  assert.deepEqual([...hosts], ["api.github.com"]);
  assert.equal(B.API, "https://api.github.com");
  assert.equal(B.BACKUP_FILE, "traderscore-portfolio.json");
});
