"""Run the Lambda handlers behind a local HTTP server with an in-memory DynamoDB.

    python -m devserver --port 3001 --seed

Requests are translated into API Gateway HTTP API (v2) events, so the React app
talks to exactly the code that runs in Lambda. DynamoDB is mocked by moto: no
AWS account or Docker needed. Not for production use.
"""

from __future__ import annotations

import argparse
import os
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from .app import make_handler, start_mock_table  # noqa: E402
from .seed import seed_demo_data  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3001)
    parser.add_argument("--seed", action="store_true", help="load 7 days of demo metrics")
    parser.add_argument("--origin", default=os.environ.get("ALLOWED_ORIGIN", "http://localhost:5173"))
    args = parser.parse_args(argv)

    repo, _mock = start_mock_table()  # mock stays active for the life of the process
    if args.seed:
        print(f"seeded {seed_demo_data(repo)} demo events")
    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.origin))
    print(f"metrics API on http://{args.host}:{args.port} (CORS origin {args.origin})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
