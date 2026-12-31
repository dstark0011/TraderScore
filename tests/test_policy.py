"""Rules that hold the design together: purity, workflow safety and wording."""
import ast
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PURE = ["config", "tickers", "parsers", "universe", "markets", "fx", "fundamentals", "metrics",
        "scoring", "rolling", "quotes"]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
PROHIBITED = re.compile(r"\b(buy\w*|sell\w*|recommend\w*|tips?|tipped|picks?|picked|picking)\b",
                        re.I)
USER_VISIBLE = ["docs/index.html", "docs/app.js", "docs/logic.js", "docs/backup.js",
                "docs/style.css", "docs/manifest.webmanifest", "docs/icon.svg", "README.md"]


@pytest.mark.parametrize("name", PURE)
def test_pure_modules_have_no_network_code_or_clock(name):
    tree = ast.parse((ROOT / "traderscore" / f"{name}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
            assert not any(alias.name.startswith("net_") for alias in node.names)
        else:
            modules = []
        for module in modules:
            top = module.split(".")[0]
            assert top not in ("requests", "yfinance", "urllib", "http", "socket", "time"), module
            assert not any(part.startswith("net_") for part in module.split(".")), module
        if isinstance(node, ast.Attribute) and node.attr in ("now", "utcnow", "today"):
            raise AssertionError(f"{name}.py reads the clock with .{node.attr}")


def test_only_net_yahoo_imports_yfinance():
    for path in (ROOT / "traderscore").glob("*.py"):
        if path.name != "net_yahoo.py":
            assert "yfinance" not in path.read_text(encoding="utf-8").replace(
                'getLogger("yfinance")', ""), path.name


def steps_of(workflow):
    for job in workflow["jobs"].values():
        yield from job.get("steps", [])


def test_workflows_exist():
    assert [p.name for p in WORKFLOWS] == ["daily.yml", "tests.yml"]


def test_nothing_is_triggered_by_issues_or_other_people():
    """Only the schedule, a manual run by someone with write access, and code pushes."""
    triggers = {}
    for path in WORKFLOWS:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        triggers[path.name] = set(workflow[True])                 # YAML reads "on" as True
        assert "issue" not in path.read_text(encoding="utf-8").lower(), path.name
    assert triggers == {"daily.yml": {"schedule", "workflow_dispatch"},
                        "tests.yml": {"push", "pull_request"}}


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_issue_text_or_expressions_in_run_blocks(path):
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    for step in steps_of(workflow):
        run = step.get("run", "")
        assert "github.event" not in run
        assert "${{" not in run                      # values reach the shell through env only
        for value in (step.get("env") or {}).values():
            assert "github.event.issue" not in str(value)
    text = path.read_text(encoding="utf-8")
    assert "issue.body" not in text and "pull_request_target" not in text
    assert "secrets." not in text


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_permissions_and_pinned_actions(path):
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    if path.name != "tests.yml":
        assert workflow["permissions"] == {}
    for job in workflow["jobs"].values():
        assert "timeout-minutes" in job
    for step in steps_of(workflow):
        if "uses" in step:
            assert re.fullmatch(r"actions/(checkout|setup-python)@[0-9a-f]{40}", step["uses"])
        if step.get("uses", "").startswith("actions/checkout") and path.name != "tests.yml":
            assert step["with"]["ref"] == "main"
        if step.get("uses", "").startswith("actions/setup-python"):
            assert step["with"]["python-version"] == "3.12"


def test_daily_workflow_scores_then_asks_for_a_pages_build():
    daily = yaml.safe_load((ROOT / ".github/workflows/daily.yml").read_text(encoding="utf-8"))
    assert daily[True]["schedule"] == [{"cron": "40 5 * * 2-6"}]
    assert list(daily["jobs"]) == ["score", "pages"]
    score, pages = daily["jobs"]["score"], daily["jobs"]["pages"]
    assert score["permissions"] == {"contents": "write"}
    assert score["concurrency"] == {"group": "traderscore-score", "cancel-in-progress": False}
    assert pages["permissions"] == {"pages": "write"} and pages["needs"] == "score"
    # The job that may ask for a Pages build runs none of the project's code.
    assert [set(step) - {"name", "continue-on-error", "env"} for step in pages["steps"]] \
        == [{"run"}]
    assert pages["steps"][0]["run"] == 'gh api -X POST "repos/$GITHUB_REPOSITORY/pages/builds"'
    commit = next(s["run"] for s in score["steps"] if "commit_push.sh" in s.get("run", ""))
    assert commit.split()[2:] == ['"Daily', 'scores"', "data", "docs/data/latest.json",
                                  "docs/data/scores.json", "docs/data/quotes.json",
                                  "docs/data/status.json", "docs/data/history"]


def test_each_job_holds_only_the_permissions_its_steps_use():
    """Least privilege, derived from what the steps do rather than from a fixed table."""
    needs = {"pages": ("pages/builds",),
             "contents": ("commit_push.sh", "actions/checkout")}
    seen = set()
    for path in WORKFLOWS:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in workflow["jobs"].items():
            granted = job.get("permissions", workflow.get("permissions") or {})
            text = " ".join(str(step.get("run", "")) + " " + str(step.get("uses", ""))
                            for step in job["steps"])
            for scope, markers in needs.items():
                used = any(marker in text for marker in markers)
                assert (scope in granted) == used, f"{path.name}:{name}: {scope}"
                seen.add((scope, used))
            # Nothing else: no job can read or write issues, pull requests or Actions.
            assert set(granted) <= set(needs), f"{path.name}:{name}"
            if "contents" in granted and "commit_push.sh" not in text:
                assert granted["contents"] == "read", f"{path.name}:{name}"
    assert ("pages", True) in seen and ("pages", False) in seen
    assert ("contents", True) in seen and ("contents", False) in seen


def test_commit_script_never_forces():
    text = (ROOT / "scripts/commit_push.sh").read_text(encoding="utf-8")
    assert "set -euo pipefail" in text and "--force" not in text and "push -f" not in text


@pytest.mark.parametrize("name", USER_VISIBLE)
def test_user_visible_files_avoid_prohibited_words(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert PROHIBITED.findall(text) == []


CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
       "img-src 'self'; manifest-src 'self'; connect-src 'self' "
       "https://raw.githubusercontent.com https://api.github.com; form-action 'none'; "
       "base-uri 'none'")


def test_page_has_no_inline_code_and_a_strict_policy():
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    assert f'<meta http-equiv="Content-Security-Policy" content="{CSP}">' in html
    assert " style=" not in html and "<style" not in html and "onclick" not in html
    assert not re.search(r"(src|href)=\"https?://", html)
    for name in ("app.js", "logic.js", "backup.js"):
        script = (ROOT / "docs" / name).read_text(encoding="utf-8")
        assert "innerHTML" not in script.replace("never innerHTML", "")
        assert "insertAdjacentHTML" not in script and "eval(" not in script
        assert "console." not in script                    # nothing is ever logged
    css = (ROOT / "docs/style.css").read_text(encoding="utf-8")
    assert "http" not in css and "border-radius: 0" in css and "gradient" not in css
    assert "box-shadow" not in css


def test_the_page_can_only_reach_the_three_hosts_it_needs():
    """Every absolute address in the page's code is one of: the data on raw GitHub, the GitHub
    API for the owner's own backup, and plain links the reader may choose to follow."""
    allowed_fetch = {"https://raw.githubusercontent.com", "https://api.github.com"}
    links = {"https://github.com", "https://finance.yahoo.com"}
    found = set()
    for name in ("app.js", "logic.js", "backup.js"):
        script = (ROOT / "docs" / name).read_text(encoding="utf-8")
        found |= {m.rstrip(".") for m in re.findall(r"https?://[A-Za-z0-9.-]+", script)}
    assert found - {"http://www.w3.org"} == allowed_fetch | links      # w3.org: the SVG namespace
    assert set(re.findall(r"https://[a-z.]+", CSP)) == allowed_fetch
    # The pure module and the backup module never touch storage or the page.
    for name in ("logic.js", "backup.js"):
        script = (ROOT / "docs" / name).read_text(encoding="utf-8")
        for word in (r"\blocalStorage\b", r"\bdocument\.\w", r"\bwindow\.\w",
                     r"\bsessionStorage\b", r"\bindexedDB\b"):
            assert not re.search(word, script), f"{name}: {word}"
    logic = (ROOT / "docs/logic.js").read_text(encoding="utf-8")
    assert "fetch(" not in logic and "Date.now" not in logic and "new Date()" not in logic


def test_the_token_is_typed_into_a_password_field_and_never_put_in_an_address():
    app = (ROOT / "docs/app.js").read_text(encoding="utf-8")
    assert 'field("backup-token", "Token", "password"' in app
    assert 'input.autocomplete = "off"' in app
    backup = (ROOT / "docs/backup.js").read_text(encoding="utf-8")
    assert backup.count("token") > 0 and backup.count('Authorization: "Bearer " + token') == 1
    for line in backup.splitlines():
        if "token" in line and ("`" in line or "API +" in line):
            raise AssertionError(f"token used while building text or an address: {line.strip()}")
    assert "sessionStorage" not in app and "document.cookie" not in app
    assert "serviceWorker" not in app                      # no worker, so no cached scores


def test_manifest_is_installable_from_the_pages_path():
    import json
    manifest = json.loads((ROOT / "docs/manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["name"] == "TraderScore" and manifest["display"] == "standalone"
    assert manifest["start_url"] == "./" and manifest["scope"] == "./"      # relative to /docs
    icons = {(i["sizes"], i["type"], i["purpose"]): i["src"] for i in manifest["icons"]}
    assert ("192x192", "image/png", "any") in icons and ("512x512", "image/png", "any") in icons
    assert ("512x512", "image/png", "maskable") in icons
    for (sizes, kind, _purpose), src in icons.items():
        data = (ROOT / "docs" / src).read_bytes()
        if kind == "image/png":
            assert data[:8] == b"\x89PNG\r\n\x1a\n"
            width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
            assert f"{width}x{height}" == sizes


DOCS_SOURCE = {".nojekyll", "app.js", "backup.js", "icon-192.png", "icon-512.png",
               "icon-maskable-512.png", "icon.svg", "index.html", "logic.js",
               "manifest.webmanifest", "style.css"}
DATA_FILES = {"fundamentals.json", "fx.json", "universe.json"}                 # data/
SITE_FILES = {"latest.json", "quotes.json", "scores.json", "status.json"}     # docs/data/
# A quoted market or portfolio field given a literal number is a pasted sample, not code.
SAMPLE_VALUE = re.compile(
    r"[\"'](score|mcap|mcap_gbp|price|px|entry_price|exit_price|units|value_gbp|proceeds_gbp|"
    r"pnl_gbp|total_value|open_value|ebitda|fcf|rate)[\"']\s*:\s*-?\d")


def unexpected_data_files(root: Path) -> list[str]:
    """Paths in the two data folders that the pipeline is not specified to write."""
    bad = []
    for folder, allowed in ((root / "data", DATA_FILES), (root / "docs" / "data", SITE_FILES)):
        if not folder.exists():
            continue
        for path in folder.rglob("*"):
            rel = path.relative_to(folder).as_posix()
            if path.is_dir():
                ok = rel == "history" and folder.name == "data" and folder.parent.name == "docs"
            elif rel.startswith("history/"):
                ok = folder.parent.name == "docs" and \
                    re.fullmatch(r"history/\d{4}-\d{2}-\d{2}\.json", rel) is not None
            else:
                ok = rel in allowed
            if not ok:
                bad.append(path.relative_to(root).as_posix())
    return sorted(bad)


def test_data_folders_hold_only_the_files_the_pipeline_writes():
    # Holds before the first run (no folders) and after any number of real runs.
    assert unexpected_data_files(ROOT) == []


def test_unexpected_files_in_the_data_folders_are_reported(tmp_path):
    for name in ("data/fx.json", "data/universe.json", "data/fundamentals.json",
                 "docs/data/latest.json", "docs/data/status.json", "docs/data/scores.json",
                 "docs/data/quotes.json", "docs/data/history/2026-12-31.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert unexpected_data_files(tmp_path) == []
    for name in ("data/prices.csv", "data/history/2026-12-31.json", "docs/data/sample.json",
                 "docs/data/history/latest.json", "docs/data/history/old/2026-12-30.json",
                 "docs/data/fx.json", "docs/data/portfolio.json",
                 "docs/data/portfolio_history.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert unexpected_data_files(tmp_path) == [
        "data/history", "data/history/2026-12-31.json", "data/prices.csv",
        "docs/data/fx.json", "docs/data/history/latest.json", "docs/data/history/old",
        "docs/data/history/old/2026-12-30.json", "docs/data/portfolio.json",
        "docs/data/portfolio_history.json", "docs/data/sample.json"]


def test_hand_written_source_holds_no_sample_market_data():
    docs = ROOT / "docs"
    assert {p.name for p in docs.iterdir() if p.name not in ("data", "fonts")} == DOCS_SOURCE
    package = {p.name for p in (ROOT / "traderscore").iterdir() if p.name != "__pycache__"}
    assert all(name.endswith(".py") for name in package), package
    sources = [docs / n for n in DOCS_SOURCE if not n.endswith(".png")] \
        + sorted((ROOT / "traderscore").glob("*.py"))
    for path in sources:
        text = path.read_text(encoding="utf-8")
        assert SAMPLE_VALUE.findall(text) == [], path.name
        # No ready-made rankings or price rows: the page starts empty until the first run.
        assert not re.search(r"[\"']top[\"']\s*:\s*\[\s*[\[{]\s*[\"'\d]", text), path.name
        assert not re.search(r"[\"']rows[\"']\s*:\s*\[\s*\[\s*[\"'\d]", text), path.name


def test_sample_value_pattern_recognises_pasted_data():
    assert SAMPLE_VALUE.search('{"ticker": "NXT.L", "score": 76.3}')
    assert SAMPLE_VALUE.search("{'entry_price': 12345.0}")
    assert not SAMPLE_VALUE.search('"score": c.score, "price": ev.price')


def test_fonts_are_the_self_hosted_set():
    fonts = sorted(p.name for p in (ROOT / "docs/fonts").iterdir())
    assert fonts == ["OFL.txt", "barlow-condensed-latin-600-normal.woff2",
                     "barlow-condensed-latin-700-normal.woff2", "barlow-latin-400-normal.woff2",
                     "barlow-latin-500-normal.woff2", "barlow-latin-600-normal.woff2"]
