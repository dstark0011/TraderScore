// Backup of the paper portfolio to a PRIVATE GitHub repo, through the contents API.
// No DOM and no storage here. `fetchFn` is passed in, so tests can watch every request.
//
// The token is used in exactly one place: the Authorization header of a request to
// https://api.github.com. It is never put in a URL, a request body, a message or a log.
import * as L from "./logic.js";

export const API = "https://api.github.com";
export const BACKUP_FILE = "traderscore-portfolio.json";

function fail(code, status) {
  return { ok: false, code, status: status || 0 };
}

function repoPath(repo) {
  return `/repos/${encodeURIComponent(repo.owner)}/${encodeURIComponent(repo.name)}`;
}

function toBase64(text) {
  let binary = "";
  for (const byte of new TextEncoder().encode(text)) binary += String.fromCharCode(byte);
  return btoa(binary);
}

function fromBase64(encoded) {
  const binary = atob(String(encoded).replace(/\s+/g, ""));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
}

// One request. Returns { status, body } or { status: 0 } when GitHub could not be reached.
async function call(fetchFn, token, method, path, body) {
  if (!L.isTokenShaped(token) || !path.startsWith("/repos/")) return { status: 0, body: null };
  const init = {
    method,
    headers: { Accept: "application/vnd.github+json", Authorization: "Bearer " + token,
      "X-GitHub-Api-Version": "2022-11-28" },
    cache: "no-store", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer",
  };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  try {
    const response = await fetchFn(API + path, init);
    let parsed = null;
    try {
      parsed = await response.json();
    } catch (err) {
      parsed = null;
    }
    const limited = response.status === 429 || (response.status === 403 && response.headers &&
      typeof response.headers.get === "function" &&
      response.headers.get("x-ratelimit-remaining") === "0");
    return { status: response.status, body: parsed, limited };
  } catch (err) {
    return { status: 0, body: null };
  }
}

function problem(answer) {
  if (answer.status === 0) return fail("offline");
  if (answer.limited) return fail("rate", answer.status);
  if (answer.status === 401) return fail("bad_token", 401);
  if (answer.status === 403 || answer.status === 404) return fail("no_access", answer.status);
  if (answer.status === 409 || answer.status === 422) return fail("conflict", answer.status);
  return fail("server", answer.status);
}

function target(settings) {
  const repo = L.parseRepo(settings && settings.repo);
  if (!repo) return { error: fail("bad_repo") };
  if (!L.isTokenShaped(settings.token)) return { error: fail("bad_form") };
  return { repo, token: settings.token };
}

// A read of the repo itself. The backup is refused unless GitHub says the repo is private.
export async function checkRepo(fetchFn, settings) {
  const t = target(settings);
  if (t.error) return t.error;
  const answer = await call(fetchFn, t.token, "GET", repoPath(t.repo));
  if (answer.status !== 200 || !answer.body || typeof answer.body !== "object") {
    return answer.status === 200 ? fail("server", 200) : problem(answer);
  }
  if (answer.body.private !== true) return fail("public", 200);
  const rights = answer.body.permissions;
  if (rights && typeof rights === "object" && rights.push === false) return fail("read_only", 200);
  return { ok: true, code: "ok", status: 200 };
}

// The backup file as it is in the repo: { ok, exists, sha, doc } (doc null if unreadable).
export async function readBackup(fetchFn, settings) {
  const t = target(settings);
  if (t.error) return t.error;
  const answer = await call(fetchFn, t.token, "GET",
    `${repoPath(t.repo)}/contents/${BACKUP_FILE}`);
  if (answer.status === 404) return { ok: true, code: "missing", exists: false, sha: null, doc: null };
  if (answer.status !== 200) return problem(answer);
  const body = answer.body;
  if (!body || typeof body !== "object" || typeof body.sha !== "string") return fail("server", 200);
  let doc = null;
  try {
    const parsed = L.parseDoc(fromBase64(body.content));
    doc = parsed.ok ? parsed.doc : null;
  } catch (err) {
    doc = null;
  }
  return { ok: true, code: doc ? "ok" : "bad_file", exists: true, sha: body.sha, doc };
}

// Write the portfolio to the repo: check the repo is private, GET the file for its sha, PUT.
// A conflict (the file changed in between) is retried once with a fresh sha.
// Without `force` the guard in logic.js decides whether the existing backup may be replaced.
export async function writeBackup(fetchFn, settings, doc, options = {}) {
  const t = target(settings);
  if (t.error) return t.error;
  let text;
  try {
    text = L.serialiseDoc(doc, true);
  } catch (err) {
    return fail("bad_file");
  }
  const repo = await checkRepo(fetchFn, settings);
  if (!repo.ok) return repo;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const current = await readBackup(fetchFn, settings);
    if (!current.ok) return current;
    if (!options.force) {
      if (current.exists && !current.doc) return fail("bad_file", 200);
      const guard = L.backupGuard(doc, current.doc);
      if (guard !== "ok") return fail(guard, 200);
    }
    const body = { message: "TraderScore backup " + String(options.day || "").slice(0, 10),
      content: toBase64(text + "\n") };
    if (current.sha) body.sha = current.sha;
    const answer = await call(fetchFn, t.token, "PUT",
      `${repoPath(t.repo)}/contents/${BACKUP_FILE}`, body);
    if (answer.status === 200 || answer.status === 201) {
      return { ok: true, code: "ok", status: answer.status };
    }
    if (answer.status !== 409 && answer.status !== 422) return problem(answer);
  }
  return fail("conflict", 409);
}

// Read the backup for a restore. The caller shows what it holds and asks before replacing.
export async function fetchBackup(fetchFn, settings) {
  const current = await readBackup(fetchFn, settings);
  if (!current.ok) return current;
  if (!current.exists) return fail("missing", 404);
  if (!current.doc) return fail("bad_file", 200);
  return { ok: true, code: "ok", doc: current.doc };
}
