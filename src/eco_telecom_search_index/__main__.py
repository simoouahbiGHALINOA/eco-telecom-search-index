"""Command-line search for the persistent telecommunications index."""

import argparse
from dataclasses import asdict
import json

from . import TelecomSearchIndex


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="telecom-search.sqlite3")
    parser.add_argument("query", nargs="?", help="search assets, incidents, and links")
    parser.add_argument(
        "--type",
        choices=("asset", "incident", "link"),
        help="limit results to one record type",
    )
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    index = TelecomSearchIndex(args.database)
    if args.query is None:
        parser.print_help()
        return
    results = index.search(args.query, entity_type=args.type, limit=args.limit)
    print(json.dumps([asdict(result) for result in results], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
