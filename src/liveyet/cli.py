"""A pull request number and a URL in, four lines and an exit code out."""

from __future__ import annotations

import argparse
import os
import sys

from liveyet.checks import check, exit_code
from liveyet.probe import HttpProbe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="liveyet",
        description="Is this pull request really running in production?",
        epilog="Exit code: 0 all four steps pass, 1 a step failed, 2 cannot tell.",
    )
    parser.add_argument("pr", type=int, help="pull request number")
    parser.add_argument("url", help="address on the running service that answers with its commit")
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY"),
        help="owner/name (default: $GITHUB_REPOSITORY)",
    )
    parser.add_argument("--build", default="build.yml", help="build workflow file (%(default)s)")
    parser.add_argument("--deploy", default="deploy.yml", help="deploy workflow file (%(default)s)")
    args = parser.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not args.repo or "/" not in args.repo:
        parser.error("pass --repo owner/name or set GITHUB_REPOSITORY")
    if not token:
        parser.error("set GITHUB_TOKEN to a token that can read the repository")
    if not args.url.startswith(("http://", "https://")):
        parser.error("the service address must start with http:// or https://")

    try:
        checks = check(args.pr, args.url, args.build, args.deploy, HttpProbe(args.repo, token))
    except OSError as e:
        print(f"liveyet: GitHub did not answer: {e}", file=sys.stderr)
        return 2
    for c in checks:
        print(f"{c.name:<16}{c.mark:<5} {c.evidence}")
    return exit_code(checks)
