"""Send events from the command line, e.g. for a post-deploy smoke test:

    python -m metrics_client --endpoint "$API_URL" orders 1 --dim region=eu-west-1
    python -m metrics_client --endpoint http://127.0.0.1:3001 --no-sign orders 3
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .client import MetricsClient, MetricsClientError


def _dimension(raw: str) -> tuple[str, str]:
    key, sep, value = raw.partition("=")
    if not sep or not key or not value:
        raise argparse.ArgumentTypeError(f"expected key=value, got {raw!r}")
    return key, value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m metrics_client", description=__doc__.splitlines()[0])
    parser.add_argument("name")
    parser.add_argument("value", type=float)
    parser.add_argument("--dim", type=_dimension, action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--endpoint", default=os.environ.get("METRICS_API_URL"),
                        help="API base URL (default: $METRICS_API_URL)")
    parser.add_argument("--region", help="needed for custom domains; read from execute-api URLs")
    parser.add_argument("--no-sign", action="store_true", help="skip SigV4 (local dev server only)")
    return parser


def main(argv: list[str] | None = None, *, client_factory=MetricsClient) -> int:
    args = build_parser().parse_args(argv)
    if not args.endpoint:
        print("error: --endpoint or METRICS_API_URL is required", file=sys.stderr)
        return 2
    try:
        client = client_factory(args.endpoint, region=args.region, sign=not args.no_sign)
        client.record(args.name, args.value, dimensions=dict(args.dim))
        ids = client.flush()
    except (MetricsClientError, ValueError) as exc:
        details = getattr(exc, "errors", None)
        print(f"error: {exc}" + (f" {json.dumps(details)}" if details else ""), file=sys.stderr)
        return 1
    print(json.dumps({"stored": len(ids), "ids": ids}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
