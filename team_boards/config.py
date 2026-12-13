"""The teams whose boards are kept, and where their data comes from."""

from dataclasses import dataclass

NIXPKGS = "NixOS/nixpkgs"
NIXKEEPER = "nixkeeper/nixkeeper"


@dataclass(frozen=True)
class Team:
    """A nixpkgs team's board and its nixkeeper list.

    Attributes:
        list: The nixkeeper list (package-lists/<list>.nix).
        org: The GitHub organization the board belongs to.
        project: The board's number (github.com/orgs/<org>/projects/<n>).
        done: The Status column whose merged init PRs join the list.
        ignored: Attributes never proposed for the list.
    """

    list: str
    org: str
    project: int
    done: str = "✅ Done"
    ignored: frozenset = frozenset()


TEAMS = {
    "gaming": Team(list="gaming", org="NixOS", project=124),
}

# The token's environment variable: a classic token with the project scope
# (to add PRs to the boards) and public_repo (to open PRs from its fork).
TOKEN_VARIABLE = "BOARD_TOKEN"

# nixkeeper-prs' digest of nixpkgs' open PRs, refreshed hourly.
DIGEST_URL = "https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/prs.json"
# Used while it's this recent.
DIGEST_MAX_AGE_HOURS = 6


def list_url(name):
    """Return the raw URL of a nixkeeper list on main."""
    return (
        f"https://raw.githubusercontent.com/{NIXKEEPER}/main/package-lists/{name}.nix"
    )


# The most PRs added to a board in one run, so a first run (or a sudden
# change in the list) fills it over a few hours instead of at once.
MAX_ADDS = 50
# The channel an init PR's attribute must be in before it's proposed: the
# one nixkeeper's sync checks the lists against.
CHANNEL_URL = "https://channels.nixos.org/nixos-unstable/nixexprs.tar.xz"
