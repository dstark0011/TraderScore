"""Command line: python -m traderscore score"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import net_wiki, pipeline
from .net_yahoo import YahooClient


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="traderscore")
    parser.add_argument("--root", default=".", help="repository folder")
    sub = parser.add_subparsers(dest="command", required=True)
    score = sub.add_parser("score", help="fetch, score and publish")
    score.add_argument("--max-refresh", default=None)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    text = args.max_refresh if args.max_refresh is not None \
        else os.environ.get("MAX_REFRESH", "")
    pipeline.run_score(Path(args.root), net_wiki.fetch, YahooClient(),
                       datetime.now(timezone.utc),
                       max_refresh=pipeline.parse_max_refresh(text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
