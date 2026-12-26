"""The teams whose boards are kept, and where their data comes from."""

from dataclasses import dataclass

NIXPKGS = "NixOS/nixpkgs"
NIXKEEPER = "nixkeeper/nixkeeper"
# nixsoftware.org's API: a catalog of nixpkgs, with categories from the
# AppStream data packages install.
NIXSOFTWARE = "https://api.nixsoftware.org/api/v1"
# nixos-unstable's package index: every package's description and homepage.
CHANNEL_INDEX = "https://channels.nixos.org/nixos-unstable/packages.json.br"
# digest-versions' package index: every package's source repository.
SOURCES_URL = (
    "https://raw.githubusercontent.com/nixkeeper/digest-versions/data/data/"
    "nixpkgs.json.gz"
)
# osgameclones.com's data: open-source remakes and clones of games, with
# their repositories and sites (CC BY 4.0).
GAME_CLONES = "https://github.com/opengaming/osgameclones/archive/master.tar.gz"
# This repository: the teams' candidates issues are here.
HOME = "nixkeeper/team-boards"


@dataclass(frozen=True)
class Columns:
    """A board's columns (its Status options), by what they hold.

    Attributes:
        backlog: A new PR with nothing else to say.
        drafts: A new draft PR.
        bot: A new PR from the update bot.
        reviewed: An open PR someone other than its author reviewed.
        approvals: One labelled with its approvals ("12.approvals: 1").
        maintainer: One a package maintainer approved
            ("12.approved-by: package-maintainer").
        issues: Issues.
        done: Merged PRs (the board's own workflows put them there).
        legacy: Old PRs a person set aside: never moved out.
    """

    backlog: str = "📋 Backlog"
    drafts: str = "🚧 Drafts"
    bot: str = "r-ryantm"
    reviewed: str = "👀 In review"
    approvals: str = "👍 Approvals"
    maintainer: str = "☑️ Approved by maintainer"
    issues: str = "Issues"
    done: str = "✅ Done"
    legacy: str = "📜 Legacy Backlog"


@dataclass(frozen=True)
class Team:
    """A nixpkgs team's board and its nixkeeper list.

    Attributes:
        list: The nixkeeper list (package-lists/<list>.nix).
        org: The GitHub organization the board belongs to.
        project: The board's number (github.com/orgs/<org>/projects/<n>).
        columns: Its board's columns.
        ignored: Attributes never proposed for the list.
        label: A nixpkgs label people give the team's PRs and issues by
            hand: any open one with it is the team's too.
        category: A desktop entry category ("Game"): the packages in
            pkgs/by-name whose desktop entry has it are proposed for the
            list too.
        words: A regex of the team's words: the packages (outside package
            sets) whose description has one are candidates for its list, in an
            issue where people tick them (candidates.py), with those named
            in merged PRs with its label.
        catalog: A category on nixsoftware.org ("games"): its packages are
            candidates too.
        clones: Whether the games osgameclones.com lists are candidates too.
    """

    list: str
    org: str
    project: int
    columns: Columns = Columns()
    ignored: frozenset = frozenset()
    label: str = None
    category: str = None
    words: str = None
    catalog: str = None
    clones: bool = False


TEAMS = {
    "gaming": Team(
        list="gaming",
        org="NixOS",
        project=124,
        label="6.topic: games",
        category="Game",
        catalog="games",
        clones=True,
        words=r"\b(games?|gaming|roguelike|roguelite|platformer|shooter|arcade|"
        r"puzzle|rpg|mmorpg|emulator|speedrun\w*|modding|mod manager)\b",
        ignored=frozenset(
            {
                # In the Game category but not for the list: a CNC tool and
                # a zoomable desktop.
                "ugs",
                "eaglemode",
                # Candidates reviewed by hand on 2026-12-13 and left out.
                "SDL2",
                "aeolus",
                "anki",
                "anki-bin",
                "anki-sync-server",
                "ankiAddons.anki-connect",
                "ankiAddons.puppy-reinforcement",
                "ankiAddons.review-heatmap",
                "anytone-emu",
                "bigquery-emulator",
                "bochs",
                "dynamips",
                "eigen2",
                "electron",
                "electron-bin",
                "em100",
                "gcstar",
                "lambda-delta",
                "lc3tools",
                "libpq",
                "libslirp",
                "oberon-risc-emu",
                "pnpm_10",
                "pw3270",
                "setbfree",
                "shairport-sync",
                "squeezelite",
                "thumbdrives",
                "tilem",
                "unicorn",
                "uxn",
            }
        ),
    ),
}

# The token's environment variable: a classic token with the project scope
# (to add PRs to the boards) and public_repo (to open PRs from its fork).
TOKEN_VARIABLE = "BOARD_TOKEN"

# nixkeeper-prs' digest of nixpkgs' open PRs and issues, refreshed hourly.
DIGEST = "https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/"
PRS_URL = DIGEST + "prs.json"
ISSUES_URL = DIGEST + "issues.json"
# Used while it's this recent.
DIGEST_MAX_AGE_HOURS = 6


def list_url(name):
    """Return the raw URL of a nixkeeper list on main."""
    return (
        f"https://raw.githubusercontent.com/{NIXKEEPER}/main/package-lists/{name}.nix"
    )


# The update bot (nixpkgs-update), as GitHub names it.
BOT = "r-ryantm"
# nixpkgs' labels for a PR's approvals, and a package maintainer's.
APPROVALS_LABEL = "12.approvals: "
MAINTAINER_LABEL = "12.approved-by: package-maintainer"

# The most PRs and issues added to a board in one run, so a first run (or a sudden
# change in the list) fills it over a few hours instead of at once.
MAX_ADDS = 50
# A PR or issue with no comment, review or commit for this long goes in
# Legacy Backlog when it's added.
LEGACY_AFTER_DAYS = 365
# nixkeeper's flake.lock on main: an init PR's attribute must be in the
# nixpkgs it pins before it's proposed, since nixkeeper's CI checks the lists
# against that nixpkgs.
LOCK_URL = f"https://raw.githubusercontent.com/{NIXKEEPER}/main/flake.lock"
NIXPKGS_TARBALL = "https://github.com/NixOS/nixpkgs/archive/{}.tar.gz"
