"""The command line: add-prs and add-inits, for one team or all."""

import argparse
import os
import sys

from . import add_inits, add_prs, config
from .github import GitHub

COMMANDS = {"add-prs": add_prs.run, "add-inits": add_inits.run}


def main(argv=None):
    """Run a command for the chosen teams; exit 1 if any failed."""
    parser = argparse.ArgumentParser(prog="team-boards", description=__doc__)
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--team", choices=sorted(config.TEAMS), action="append")
    parser.add_argument(
        "--apply", action="store_true", help="make the changes (default: only say them)"
    )
    args = parser.parse_args(argv)
    token = os.environ.get(config.TOKEN_VARIABLE)
    if not token:
        sys.exit(f"{config.TOKEN_VARIABLE} isn't set: reading a board needs a token")
    github = GitHub(token)
    failed = False
    for name in args.team or sorted(config.TEAMS):
        try:
            COMMANDS[args.command](github, config.TEAMS[name], apply=args.apply)
        except Exception as e:  # noqa: BLE001 - one team's failure isn't the others'
            print(f"{name}: failed: {e}", file=sys.stderr)
            failed = True
    sys.exit(1 if failed else 0)
