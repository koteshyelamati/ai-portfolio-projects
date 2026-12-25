"""AWS Glue Python shell entry point for the orders pipeline.

Glue passes job arguments as ``--raw_bucket value`` (underscores) alongside its
own (``--JOB_NAME``, ``--job-bookmark-option`` …). This script picks out the
pipeline's arguments and runs ``pipeline.job``, which Glue loads from the wheel
given in ``--extra-py-files``.
"""

from __future__ import annotations

import sys
from typing import Dict, List, Optional, Sequence

REQUIRED = ["raw_bucket", "raw_prefix", "curated_bucket"]
OPTIONAL = [
    "curated_prefix", "quarantine_prefix", "manifest_prefix", "index_prefix", "max_reject_ratio", "run_id",
]


def resolved_options(argv: Sequence[str], names: Sequence[str]) -> Dict[str, str]:
    """``awsglue.utils.getResolvedOptions`` when running in Glue, a compatible parser otherwise."""
    try:
        from awsglue.utils import getResolvedOptions  # type: ignore[import-not-found]
    except ImportError:
        getResolvedOptions = None
    if getResolvedOptions is not None:  # pragma: no cover - only inside Glue
        return getResolvedOptions(list(argv), list(names))
    found: Dict[str, str] = {}
    args = list(argv[1:])
    for i, arg in enumerate(args):
        if arg.startswith("--") and arg[2:] in names and i + 1 < len(args):
            found[arg[2:]] = args[i + 1]
    missing = [n for n in names if n not in found]
    if missing:
        raise SystemExit(f"missing job arguments: {', '.join('--' + n for n in missing)}")
    return found


def to_cli_args(argv: Sequence[str]) -> List[str]:
    options = resolved_options(argv, REQUIRED)
    present = [n for n in OPTIONAL if f"--{n}" in argv]
    if present:
        options.update(resolved_options(argv, present))
    cli: List[str] = []
    for name in REQUIRED + OPTIONAL:
        value: Optional[str] = options.get(name)
        if value is not None and value != "":
            cli += ["--" + name.replace("_", "-"), value]
    return cli


def main(argv: Sequence[str] = tuple(sys.argv)) -> int:
    from pipeline.job import main as job_main

    return job_main(to_cli_args(argv))


if __name__ == "__main__":  # pragma: no cover
    code = main()
    if code:
        # A non-zero exit marks the Glue run FAILED, which is what alarms watch.
        sys.exit(code)
