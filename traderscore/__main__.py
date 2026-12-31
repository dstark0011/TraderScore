"""Command line: python -m traderscore score | portfolio | reply"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import pipeline, store


def _github():
    from .net_github import GitHubClient
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return None
    return GitHubClient(token, repo)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="traderscore")
    parser.add_argument("--root", default=".", help="repository folder")
    sub = parser.add_subparsers(dest="command", required=True)
    score = sub.add_parser("score", help="fetch, score and publish")
    score.add_argument("--max-refresh", default=None)
    port = sub.add_parser("portfolio", help="sweep tracking issues and value positions")
    port.add_argument("--out", default="results.json")
    port.add_argument("--only-sweep", action="store_true")
    reply = sub.add_parser("reply", help="comment on and close handled issues")
    reply.add_argument("--in", dest="infile", default="results.json")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    root = Path(args.root)
    now = datetime.now(timezone.utc)

    if args.command == "score":
        from . import net_wiki
        from .net_yahoo import YahooClient
        text = args.max_refresh if args.max_refresh is not None \
            else os.environ.get("MAX_REFRESH", "")
        pipeline.run_score(root, net_wiki.fetch, YahooClient(), now,
                           max_refresh=pipeline.parse_max_refresh(text))
        return 0

    if args.command == "portfolio":
        from .net_yahoo import YahooClient
        github = _github()
        if github is None:
            logging.warning("no GH_TOKEN or GITHUB_REPOSITORY: tracking issues are not read")
        owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
        results = pipeline.run_portfolio(root, YahooClient(), github, now, owner,
                                         only_sweep=args.only_sweep)
        store.save(args.out, results, indent=1)
        return 0

    github = _github()
    results = store.load(args.infile, [])
    if github is None:
        logging.warning("no GH_TOKEN or GITHUB_REPOSITORY: nothing was sent")
        return 0
    failures = pipeline.run_reply(github, results)
    if failures:
        # Shown on the workflow run page. The next sweep sends the missing replies again.
        print(f"::warning title=TraderScore::{failures} tracking "
              f"{'reply' if failures == 1 else 'replies'} could not be sent; "
              "the next run sends them again")
    return 0


if __name__ == "__main__":
    sys.exit(main())
