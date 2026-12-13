"""Add a team's open nixpkgs PRs to its board.

A PR is the team's when its title names a package on the team's nixkeeper
list ("foo: 1.0 -> 1.1"), or when every package it touches is on the list
(a PR titled otherwise, "Joycond: fix pairing", "nixos/fex: init module").
A treewide PR touching a few of them as well isn't.
"""

from datetime import UTC, datetime, timedelta

from . import board, config, lists, titles


def digest(github, now):
    """Return nixpkgs' open PRs, from nixkeeper-prs' digest.

    Raises:
        ValueError: The digest is older than DIGEST_MAX_AGE_HOURS.
    """
    data = github.get(config.DIGEST_URL)
    made = datetime.fromisoformat(data["generatedAt"].replace("Z", "+00:00"))
    if now - made > timedelta(hours=config.DIGEST_MAX_AGE_HOURS):
        raise ValueError(f"the PR digest is from {data['generatedAt']}: too old")
    return data["prs"]


def is_teams(pr, listed):
    """Return whether a digest PR is about the list's packages.

    Args:
        pr: A PR as the digest has it ("title", "packages").
        listed: The list's attributes, in lower case.
    """
    if {n.lower() for n in titles.names(pr["title"])} & listed:
        return True
    touched = {p.lower() for p in pr.get("packages") or []}
    return bool(touched) and touched <= listed


def run(github, team, apply=False, now=None, log=print):
    """Add the team's open PRs that aren't on its board yet.

    Args:
        apply: Add them; otherwise only say which.

    Returns:
        The PR numbers added (or that would be).
    """
    now = now or datetime.now(UTC)
    listed = {
        a.lower() for a in lists.attrs(github.get_text(config.list_url(team.list)))
    }
    prs = [pr for pr in digest(github, now) if is_teams(pr, listed)]
    project, on_board = board.items(github, team)
    known = {item["number"] for item in on_board}
    new = [pr["n"] for pr in prs if pr["n"] not in known]
    ready = board.addable(github, project, new)
    chosen = sorted(ready)[: config.MAX_ADDS]
    log(
        f"{team.list}: {len(prs)} open PRs are the team's, {len(new)} not on the "
        f"board, {len(ready)} can be added; adding {len(chosen)}"
        + ("" if apply else " (dry run)")
    )
    titled = {pr["n"]: pr["title"] for pr in prs}
    for n in chosen:
        log(f"  #{n} {titled[n]}")
        if apply:
            board.add(github, project, ready[n])
    return chosen
