"""Keep a team's board in step: add its PRs and issues, move reviewed PRs on.

A PR is the team's when its title names a package on the team's nixkeeper
list ("foo: 1.0 -> 1.1"), or when every package it touches is on the list
(a PR titled otherwise, "Joycond: fix pairing", "nixos/fex: init module").
A treewide PR touching a few of them as well isn't. An issue is the
team's when its title names one: "foo: crashes on start", or nixpkgs'
templates, "Build failure: foo", "Update request: foo 1.0 → 1.1". Any PR
or issue with the team's label (people add it by hand) is the team's too.

A new PR or issue with no comment, review or commit for a year goes in
Legacy Backlog. Otherwise a new draft PR goes in Drafts; another new PR
in the column its reviews say (below), or else the update bot's column or
Backlog; a new issue in Issues. An open PR on the
board moves on when it gets a review (In review), an approvals label
(Approvals) or a package maintainer's approval (Approved by maintainer):
forward only, and only when that came after the item was last changed, so
moving it back by hand sticks. Drafts aren't moved, and nothing is moved
out of Done, Issues or Legacy Backlog.
"""

import re
from datetime import UTC, datetime, timedelta

from . import board, config, lists, titles

# nixpkgs' issue templates: the package comes after the colon.
TEMPLATE = re.compile(
    r"^\s*(?:\[[^\]]*\]\s*)*(?:build failure|update request|package broken"
    r"|broken package|regression)\s*:\s*([\w.+-]+)",
    re.IGNORECASE,
)
# A card changed within this long of being added was only being placed.
UNTOUCHED = timedelta(minutes=10)
# team-boards' first run that changed a board: the same account's cards
# from before were added by hand.
FIRST_RUN = "2026-12-13T11:00:00Z"
# The columns a review moves a PR to, in order.
RANK = {"reviewed": 1, "approvals": 2, "maintainer": 3}


def digest(github, url, key, now):
    """Return a list from nixkeeper-prs' digest (key: "prs" or "issues").

    Raises:
        ValueError: The digest is older than DIGEST_MAX_AGE_HOURS.
    """
    data = github.get(url)
    made = datetime.fromisoformat(data["generatedAt"].replace("Z", "+00:00"))
    if now - made > timedelta(hours=config.DIGEST_MAX_AGE_HOURS):
        raise ValueError(f"the digest's {key} are from {data['generatedAt']}: too old")
    return data[key]


def is_teams_pr(pr, listed):
    """Return whether a digest PR is about the list's packages.

    Args:
        pr: A PR as the digest has it ("title", "packages").
        listed: The list's attributes, in lower case.
    """
    if {n.lower() for n in titles.names(pr["title"])} & listed:
        return True
    touched = {p.lower() for p in pr.get("packages") or []}
    return bool(touched) and touched <= listed


def is_teams_issue(issue, listed):
    """Return whether a digest issue's title names one of the list's packages."""
    names = {n.lower() for n in titles.names(issue["title"])}
    if m := TEMPLATE.match(issue["title"]):
        names.add(m.group(1).lower())
    return bool(names & listed)


def review_column(pr):
    """Return the column a PR's reviews put it in, and since when.

    Returns:
        ("maintainer" | "approvals" | "reviewed", when: the label added or
        review sent; "" when its time is unknown), or None.
    """
    labels = pr["labels"]
    if config.MAINTAINER_LABEL in labels:
        return "maintainer", pr["labeled"].get(config.MAINTAINER_LABEL, "")
    approvals = [n for n in labels if n.startswith(config.APPROVALS_LABEL)]
    if approvals:
        return "approvals", max(pr["labeled"].get(n, "") for n in approvals)
    if pr["reviewed"]:
        return "reviewed", max(pr["reviewed"])
    return None


def stale(found, now):
    """Return whether a PR or issue has had no activity for LEGACY_AFTER_DAYS."""
    last = datetime.fromisoformat(found["active"].replace("Z", "+00:00"))
    return now - last > timedelta(days=config.LEGACY_AFTER_DAYS)


def first_column(found, now=None):
    """Return the column a PR or issue goes in when added (a Columns key).

    Args:
        now: When it's added; without it, never Legacy Backlog.
    """
    if now and stale(found, now):
        return "legacy"
    if found["kind"] == "issue":
        return "issues"
    if found["draft"]:
        return "drafts"
    if review := review_column(found):
        return review[0]
    return "bot" if found["author"] == config.BOT else "backlog"


def move_to(item, columns, backfill=False):
    """Return the column an open PR on the board moves to (a key), or None.

    Forward only, and only when what moves it came after the item was last
    changed (unless backfill): a PR moved back by hand stays there. A draft
    stays where it is: it isn't ready for review yet.
    """
    if item["kind"] != "pr" or not item["open"] or item["archived"] or item["draft"]:
        return None
    if item["status"] in (columns.done, columns.issues, columns.legacy):
        return None
    review = review_column(item)
    if not review:
        return None
    key, since = review
    current = next((k for k in RANK if getattr(columns, k) == item["status"]), None)
    if RANK[key] <= RANK.get(current, 0):
        return None
    if not backfill and since <= item["updated"]:
        return None
    return key


def relegate(item, columns, login, now):
    """Return whether a card goes to Legacy Backlog as if it were added now.

    Only cards login added since FIRST_RUN that nobody changed since
    (updated within UNTOUCHED of being added), still open and outside Done
    and Legacy Backlog: the team's own cards stay where it put them.
    """
    if item["creator"] != login or item["created"] < FIRST_RUN:
        return False
    if not item["open"] or item["archived"]:
        return False
    if item["status"] in (columns.done, columns.legacy):
        return False
    added = datetime.fromisoformat(item["created"].replace("Z", "+00:00"))
    updated = datetime.fromisoformat(item["updated"].replace("Z", "+00:00"))
    return updated - added <= UNTOUCHED and stale(item, now)


def options(team, field):
    """Return the Status field's id and its option ids by Columns key.

    Raises:
        LookupError: The board has no such column.
    """
    field_id, by_name = field
    found = {}
    for key, name in vars(team.columns).items():
        if name not in by_name:
            raise LookupError(f"the board has no {name!r} column")
        found[key] = by_name[name]
    return field_id, found


def run(
    github, team, apply=False, now=None, backfill=False, relegate_old=False, log=print
):
    """Add the team's PRs and issues to its board, and move reviewed PRs on.

    Args:
        apply: Make the changes; otherwise only say them.
        backfill: Move PRs whatever the time of their review (a first run).
        relegate_old: Also move the cards this token's account added, and
            nobody changed since, to Legacy Backlog when they'd go there
            now (once, after the rule was added).

    Returns:
        ({number: column key}: added, {number: column key}: moved).
    """
    now = now or datetime.now(UTC)
    listed = {
        a.lower() for a in lists.attrs(github.get_text(config.list_url(team.list)))
    }
    prs = [
        p for p in digest(github, config.PRS_URL, "prs", now) if is_teams_pr(p, listed)
    ]
    issues = [
        i
        for i in digest(github, config.ISSUES_URL, "issues", now)
        if is_teams_issue(i, listed)
    ]
    found = board.items(github, team)
    project = found["id"]
    field, column = options(team, found["status"])
    known = {item["number"] for item in found["items"]}
    numbers = {x["n"] for x in prs + issues}
    labelled = board.labelled(github, team.label) if team.label else set()
    new = sorted((numbers | labelled) - known)
    ready = board.addable(github, project, new)
    chosen = sorted(ready)[: config.MAX_ADDS]
    dry = "" if apply else " (dry run)"
    log(
        f"{team.list}: {len(prs)} open PRs and {len(issues)} issues are the "
        f"team's by its list, {len(labelled - numbers)} more by its label; "
        f"{len(new)} not on the board, {len(ready)} can be added; "
        f"adding {len(chosen)}{dry}"
    )
    added = {}
    for n in chosen:
        key = first_column(ready[n], now)
        added[n] = key
        log(f"  + #{n} {ready[n]['title']} → {getattr(team.columns, key)}")
        if apply:
            item = board.add(github, project, ready[n]["id"])
            board.set_status(github, project, item, field, column[key])
    moved = {}
    login = github.rest("GET", "/user")["login"] if relegate_old else None
    for item in found["items"]:
        if relegate_old and relegate(item, team.columns, login, now):
            key = "legacy"
        else:
            key = move_to(item, team.columns, backfill)
        if not key:
            continue
        moved[item["number"]] = key
        log(
            f"  → #{item['number']} {item['title']}: {item['status']} → "
            f"{getattr(team.columns, key)}{dry}"
        )
        if apply:
            board.set_status(github, project, item["item"], field, column[key])
    return added, moved
