"""Query one verified local CURATED snapshot with explicit comparable scope."""

import argparse
import json

from data.analytics.catalog import connect
from data.analytics.kpis import Scope, mtd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("root", "run-id", "data-source", "adapter", "role", "cost-basis", "as-of"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--currency", default="USD")
    parser.add_argument(
        "--scope-type", default="global", choices=("global", "account", "service", "team")
    )
    parser.add_argument("--scope-id", default="*")
    args = parser.parse_args()
    try:
        scope = Scope(
            args.data_source,
            args.adapter,
            args.role,
            args.currency,
            args.cost_basis,
            args.scope_type,
            args.scope_id,
        )
        with connect(args.root, args.run_id) as conn:
            result = mtd(conn, scope, args.as_of)
        print(
            json.dumps(
                {
                    "scope": vars(scope),
                    "snapshot": args.run_id,
                    "label": "DEMO" if args.data_source == "synthetic" else args.data_source,
                    **result,
                },
                default=str,
                indent=2,
            )
        )
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Local query refused: {exc}\n")


if __name__ == "__main__":
    main()
