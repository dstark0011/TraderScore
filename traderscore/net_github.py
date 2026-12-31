"""NETWORK. GitHub REST for issues. JSON through requests; never shells out."""
from __future__ import annotations

import requests

from . import config

TIMEOUT_S = 20


class GitHubClient:
    def __init__(self, token: str, repo: str, session=None):
        self.repo = repo
        self.session = session or requests.Session()
        self.headers = {"Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                        "User-Agent": "TraderScore"}

    def _url(self, path: str) -> str:
        return f"{config.GITHUB_API}/repos/{self.repo}{path}"

    def _send(self, method: str, path: str, **kwargs):
        response = self.session.request(method, self._url(path), headers=self.headers,
                                        timeout=TIMEOUT_S, **kwargs)
        response.raise_for_status()
        return response.json()

    def list_open_issues(self, creator: str) -> list[dict]:
        """Open issues created by `creator`, oldest first. May include pull requests."""
        out: list[dict] = []
        for page in range(1, 11):
            batch = self._send("GET", "/issues", params={
                "state": "open", "creator": creator, "sort": "created", "direction": "asc",
                "per_page": 100, "page": page})
            if not isinstance(batch, list):
                break
            out.extend(batch)
            if len(batch) < 100:
                break
        return out

    def comment(self, number: int, text: str) -> None:
        self._send("POST", f"/issues/{int(number)}/comments", json={"body": text})

    def close(self, number: int, reason: str) -> None:
        reason = reason if reason in ("completed", "not_planned") else "not_planned"
        self._send("PATCH", f"/issues/{int(number)}",
                   json={"state": "closed", "state_reason": reason})
