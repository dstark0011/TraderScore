"""NETWORK. Wikipedia pages for the index lists."""
from __future__ import annotations

import time

import requests

from . import config

TIMEOUT_S = 20
WAITS_S = (2, 5)


def url_for(index: str) -> str:
    return config.WIKI_BASE + config.INDICES[index][3]


def fetch(index: str, session=None, sleep=time.sleep) -> str:
    """HTML of the page for one index. Three tries, waiting 2 s then 5 s."""
    get = (session or requests).get
    last: Exception | None = None
    for attempt in range(len(WAITS_S) + 1):
        try:
            response = get(url_for(index), timeout=TIMEOUT_S,
                           headers={"User-Agent": config.WIKI_USER_AGENT})
            response.raise_for_status()
            return response.text
        except Exception as exc:                      # noqa: BLE001 - retried, then re-raised
            last = exc
            if attempt < len(WAITS_S):
                sleep(WAITS_S[attempt])
    raise last
