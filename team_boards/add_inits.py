"""Propose the new packages on a team's board for its nixkeeper list.

The board's Done column has the team's merged PRs. Those titled
"foo: init at 1.0" add a package; so does a package in pkgs/by-name whose
desktop entry has the team's category ("Game"). Once the nixpkgs nixkeeper
pins has it (its CI checks the lists against that), it's proposed for the
list in one PR to nixkeeper, from the token's fork of it (or a branch of nixkeeper
itself, when the token's account has no fork). A person merges
it, or closes it: the attributes of a PR closed without merging aren't
proposed again. The team's ignored attributes never are.
"""

import base64
import datetime
import functools
import json
import os
import re
import subprocess

from . import board, candidates, config, lists, titles
from .github import Unavailable

# Hidden in the PR's description: the attributes it proposes.
MARKER = re.compile(r"<!-- team-boards: (\S+) attrs=([^ ]*) -->")
FILE = "package-lists/{}.nix"

# A nixpkgs' packages (NIXPKGS, a tarball URL), without aliases, as the
# channel index has them (and nixkeeper's CI checks the lists): which of the
# names (NAMES, a JSON list) it has. A nested name's sets must be ones the
# index descends into, never a package's own attributes.
EXISTS = """
let
  pkgs = import (builtins.fetchTarball (builtins.getEnv "NIXPKGS")) {
    system = "x86_64-linux";
    config = { allowAliases = false; allowUnfree = true; };
    overlays = [ ];
  };
  inherit (pkgs) lib;
  names = builtins.fromJSON (builtins.getEnv "NAMES");
  at = path: lib.attrByPath path null pkgs;
  ok = f: let r = builtins.tryEval (f null); in r.success && r.value == true;
  indexed = path: ok (_: let s = at path; in
    builtins.isAttrs s && !lib.isDerivation s
    && (s.recurseForDerivations or false) == true);
  has = n:
    let path = lib.splitString "." n; in
    builtins.all (k: indexed (lib.take k path)) (lib.range 1 (builtins.length path - 1))
    && ok (_: lib.isDerivation (at path));
in
builtins.filter has names
"""


def nixpkgs_node(lock):
    """Return nixpkgs' node in a flake.lock (parsed): the root's input."""
    return lock["nodes"][lock["nodes"]["root"]["inputs"]["nixpkgs"]]


def pinned(github):
    """Return the nixpkgs revision nixkeeper's flake.lock on main pins."""
    return nixpkgs_node(json.loads(github.get_text(config.LOCK_URL)))["locked"]["rev"]


def newest(github):
    """Return the newest commit of the branch nixkeeper's nixpkgs follows
    (nixos-unstable), as flake.lock's "locked" has it, fetched by Nix."""
    original = nixpkgs_node(json.loads(github.get_text(config.LOCK_URL)))["original"]
    url = f"github:{original['owner']}/{original['repo']}/{original['ref']}"
    out = json.loads(
        subprocess.run(
            ["nix", "flake", "prefetch", "--json", url],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    return {**out["locked"], "narHash": out["hash"]}


def bumped(text, locked):
    """Return a flake.lock's text with nixpkgs locked at another commit."""
    lock = json.loads(text)
    nixpkgs_node(lock)["locked"] = locked
    return json.dumps(lock, indent=2, sort_keys=True) + "\n"


def bump(waiting, listed, exists, latest, exists_at, log):
    """Return the newer nixpkgs to pin in the proposal, or None: the newest
    nixos-unstable, when it has some of the packages waiting for the pin
    and still has every listed one the pin has (removing them is the
    weekly update's work, in nixkeeper).

    Args:
        waiting: Names the pinned nixpkgs lacks.
        listed: The list's attributes.
        exists: Which of some names the pinned nixpkgs has.
        latest: Returns the newest nixos-unstable's "locked", as newest().
        exists_at: Returns a revision's exists, as in_nixpkgs takes it.

    Returns:
        (its "locked", the waiting names it has), or None.
    """
    locked = latest()
    at = exists_at(locked["rev"])
    ready = at(set(waiting))
    if not ready:
        return None
    gone = exists(set(listed)) - at(set(listed))
    if gone:
        log(
            f"  nixos-unstable {locked['rev'][:12]} has {', '.join(sorted(ready))}, "
            f"but not {', '.join(sorted(gone))} (listed): left for the weekly update"
        )
        return None
    return locked, ready


# A desktop entry's categories, in Nix (makeDesktopItem's
# categories = [ "Game" ... ]) or in a .desktop file (Categories=Game;...).
NIX_CATEGORIES = re.compile(r"categories\s*=\s*\[([^\]]*)\]")
DESKTOP_CATEGORIES = re.compile(r"^Categories=(.*)$", re.M)


@functools.cache
def source(rev):
    """Return the path of nixpkgs' source at rev, fetched by Nix."""
    url = config.NIXPKGS_TARBALL.format(rev)
    return subprocess.run(
        [
            "nix",
            "eval",
            "--impure",
            "--raw",
            "--expr",
            f'builtins.fetchTarball "{url}"',
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def has_category(text, category):
    """Return whether a package's files give its desktop entry a category."""
    for m in NIX_CATEGORIES.finditer(text):
        if f'"{category}"' in m.group(1):
            return True
    return any(
        category in m.group(1).strip().strip('";').split(";")
        for m in DESKTOP_CATEGORIES.finditer(text)
    )


def in_category(root, category):
    """Return the packages in nixpkgs' pkgs/by-name (under root) whose
    .nix or .desktop files give their desktop entry a category."""
    by_name = os.path.join(root, "pkgs", "by-name")
    found = set()
    for shard in sorted(os.listdir(by_name)):
        if not os.path.isdir(os.path.join(by_name, shard)):
            continue
        for name in os.listdir(os.path.join(by_name, shard)):
            text = ""
            for folder, _, files in os.walk(os.path.join(by_name, shard, name)):
                for f in files:
                    if f.endswith((".nix", ".desktop")):
                        with open(os.path.join(folder, f), errors="replace") as file:
                            text += file.read() + "\n"
            if has_category(text, category):
                found.add(name)
    return found


def in_nixpkgs(rev, names):
    """Return which of names nixpkgs at rev has, with nix eval."""
    if not names:
        return set()
    out = subprocess.run(
        ["nix", "eval", "--impure", "--json", "--expr", EXISTS],
        env={
            **os.environ,
            "NIXPKGS": config.NIXPKGS_TARBALL.format(rev),
            "NAMES": json.dumps(sorted(names)),
        },
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return set(json.loads(out))


def branch(team):
    """Return the branch for a team's proposals."""
    return f"team-boards/{team.list}"


def where(github):
    """Return the repository the proposals' branch goes to, and its owner.

    That's the token's account's fork of nixkeeper, or nixkeeper itself when
    it has none (its maintainer's token can write there).
    """
    login = github.rest("GET", "/user")["login"]
    name = config.NIXKEEPER.split("/")[1]
    try:
        fork = github.rest("GET", f"/repos/{login}/{name}")
    except Unavailable as e:
        if e.code != 404:
            raise
        fork = None
    if fork and (fork.get("parent") or {}).get("full_name") == config.NIXKEEPER:
        return fork["full_name"], login
    return config.NIXKEEPER, config.NIXKEEPER.split("/")[0]


def proposals(github, owner, team):
    """Return the proposals' PRs to nixkeeper for a team, open and closed.

    Returns:
        (the open one or None, the attributes of those closed unmerged).
    """
    head = f"{owner}:{branch(team)}"
    pulls = github.rest("GET", f"/repos/{config.NIXKEEPER}/pulls?head={head}&state=all")
    open_pr, rejected = None, set()
    for pr in pulls:
        m = MARKER.search(pr.get("body") or "")
        attrs = set(filter(None, m.group(2).split(","))) if m else set()
        if pr["state"] == "open":
            open_pr = (pr, attrs)
        elif not pr.get("merged_at"):
            rejected |= attrs
    return open_pr, rejected


def day(timestamp):
    """Return a Unix time's UTC day, as 2026-12-09."""
    return datetime.datetime.fromtimestamp(timestamp, datetime.UTC).date().isoformat()


def why(team, reason):
    """Return why a package is proposed, from its reason in found: an init
    PR's number, None for the desktop category, or the issue it was ticked in."""
    if reason is None:
        return f"its desktop entry's category is {team.category}"
    if isinstance(reason, str):
        return f"ticked in {reason}"
    return f"{config.NIXPKGS}#{reason}"


def describe(team, found, newer=None):
    """Return a proposal's title and description.

    Args:
        found: {attribute: why it's proposed, as why() takes it}.
        newer: nixpkgs' "locked" the proposal pins too, or None.
    """
    names = sorted(found)
    shown = ", ".join(names) if len(names) <= 3 else f"{len(names)} packages"
    title = f"package-lists: add {shown} to {team.list}"
    board_url = f"https://github.com/orgs/{team.org}/projects/{team.project}"
    lines = [
        f"New packages for the {team.list} list, in the nixpkgs nixkeeper "
        f"pins: init PRs merged on the team's board ({board_url})"
        + (", packages ticked in its candidates issue" if team.words else "")
        + (
            f", and packages whose desktop entry is in the {team.category} category"
            if team.category
            else ""
        )
        + ":",
        "",
        *(f"- `{a}`: {why(team, found[a])}" for a in names),
        "",
        *(
            [
                "It updates nixpkgs in flake.lock too, to the newest nixos-unstable "
                f"({newer['rev'][:12]}, {day(newer['lastModified'])}): the pinned "
                "one doesn't have some of these yet.",
                "",
            ]
            if newer
            else []
        ),
        "Opened by nixkeeper/team-boards. Close it to leave these out: "
        "they won't be proposed again.",
        "",
        f"<!-- team-boards: {team.list} attrs={','.join(names)} -->",
    ]
    return title, "\n".join(lines)


def publish(github, place, team, found, open_pr, newer=None):
    """Open or update the proposal: its branch, then the PR.

    Args:
        place: (the branch's repository, its owner), from where().
        newer: nixpkgs' "locked" to pin in flake.lock too, or None.
    """
    fork, owner = place
    name = branch(team)
    path = FILE.format(team.list)
    # Its main (a fork's, brought up to date); the branch, made again from it.
    if fork != config.NIXKEEPER:
        github.rest("POST", f"/repos/{fork}/merge-upstream", {"branch": "main"})
    main = github.rest("GET", f"/repos/{fork}/git/ref/heads/main")["object"]["sha"]
    try:
        github.rest("GET", f"/repos/{fork}/git/ref/heads/{name}")
        github.rest(
            "PATCH",
            f"/repos/{fork}/git/refs/heads/{name}",
            {"sha": main, "force": True},
        )
    except Unavailable as e:
        if e.code != 404:
            raise
        github.rest(
            "POST",
            f"/repos/{fork}/git/refs",
            {"ref": f"refs/heads/{name}", "sha": main},
        )
    current = github.rest("GET", f"/repos/{fork}/contents/{path}?ref={name}")
    text = base64.b64decode(current["content"]).decode()
    title, body = describe(team, found, newer)
    github.rest(
        "PUT",
        f"/repos/{fork}/contents/{path}",
        {
            "message": title,
            "content": base64.b64encode(lists.add(text, found).encode()).decode(),
            "sha": current["sha"],
            "branch": name,
        },
    )
    if newer:
        lock = github.rest("GET", f"/repos/{fork}/contents/flake.lock?ref={name}")
        text = base64.b64decode(lock["content"]).decode()
        github.rest(
            "PUT",
            f"/repos/{fork}/contents/flake.lock",
            {
                "message": "flake.lock: update nixpkgs",
                "content": base64.b64encode(bumped(text, newer).encode()).decode(),
                "sha": lock["sha"],
                "branch": name,
            },
        )
    if open_pr:
        number = open_pr[0]["number"]
        github.rest(
            "PATCH",
            f"/repos/{config.NIXKEEPER}/pulls/{number}",
            {"title": title, "body": body},
        )
        return number
    pr = github.rest(
        "POST",
        f"/repos/{config.NIXKEEPER}/pulls",
        {
            "title": title,
            "body": body,
            "head": f"{owner}:{name}",
            "base": "main",
            "maintainer_can_modify": True,
        },
    )
    return pr["number"]


def in_sets(found, listed, exists):
    """Return found, with each name nixpkgs lacks at the top level
    replaced by the same name in one of the list's package sets
    (obs-aitum-stream-suite: obs-studio-plugins.obs-aitum-stream-suite),
    when nixpkgs has it there and the list doesn't yet; dropped when the
    list has it there already.

    Args:
        found: {name: init PR number}.
        listed: The list's attributes.
        exists: Which of some names nixpkgs has.
    """
    sets = sorted({a.rsplit(".", 1)[0] for a in listed if "." in a})
    lowered = {a.lower() for a in listed}
    missing = {a for a in found if "." not in a} - exists(set(found))
    nested = {f"{s}.{a}": a for a in missing for s in sets}
    present = exists(set(nested))
    result = dict(found)
    for full in sorted(present):
        short = nested[full]
        if short not in result:
            continue
        if full.lower() in lowered:
            del result[short]  # listed already, in its set
        else:
            result[full] = result.pop(short)
    return result


def run(
    github,
    team,
    apply=False,
    exists=None,
    categorized=None,
    suggest=None,
    latest=None,
    exists_at=None,
    log=print,
):
    """Propose the board's merged init PRs' packages for the team's list,
    those in the team's desktop category, and those ticked in its
    candidates issue (which is updated too: candidates.py).

    Args:
        apply: Open or update the PR; otherwise only say what it'd have.
        exists: Which of some names nixpkgs has; by default, the nixpkgs
            nixkeeper pins.
        categorized: Returns the packages in the team's category; by
            default, those in the nixpkgs nixkeeper pins.
        suggest: Returns the team's candidates, as candidates.find() does;
            by default, from the nixpkgs nixkeeper pins.
        latest: Returns the newest nixos-unstable, as newest() does: the
            proposal pins it when it has packages waiting for the pin.
        exists_at: Returns which of some names a nixpkgs revision has, as
            in_nixpkgs does.

    Returns:
        {attribute: init PR number, None for one in the category, or the
        issue it was ticked in}: what's proposed.
    """
    if (
        exists is None
        or (categorized is None and team.category)
        or (suggest is None and team.words)
    ):
        rev = pinned(github)
    if exists is None:
        exists = functools.partial(in_nixpkgs, rev)
    if categorized is None:
        categorized = (
            (lambda: in_category(source(rev), team.category)) if team.category else set
        )
    listed = lists.attrs(github.get_text(config.list_url(team.list)))
    lowered = {a.lower() for a in listed}
    found = {}
    for item in board.items(github, team)["items"]:
        if (
            item["kind"] != "pr"
            or item["status"] != team.columns.done
            or not item["merged"]
        ):
            continue
        for name in titles.inits(item["title"]):
            if name.lower() not in lowered and name not in team.ignored:
                found.setdefault(name, item["number"])
    for name in sorted(categorized()):
        if name.lower() not in lowered and name not in team.ignored:
            found.setdefault(name, None)
    place = where(github)
    open_pr, rejected = proposals(github, place[1], team)
    if team.words:
        if suggest is None:
            suggest = functools.partial(
                candidates.find, github, team, rev, source(rev), exists, log
            )
        ticked = candidates.review(
            github,
            team,
            listed,
            skip=team.ignored | set(found),
            rejected=rejected,
            apply=apply,
            log=log,
            find_them=suggest,
        )
        for name, where_ticked in ticked.items():
            found.setdefault(name, where_ticked)
    found = {a: n for a, n in found.items() if a not in rejected}
    found = in_sets(found, listed, exists)
    present = exists(set(found))
    waiting = sorted(set(found) - present)
    newer = None
    if waiting:
        got = bump(
            waiting,
            listed,
            exists,
            latest or (lambda: newest(github)),
            exists_at or (lambda rev: functools.partial(in_nixpkgs, rev)),
            log,
        )
        if got:
            newer, ready = got
            present |= ready
            waiting = sorted(set(waiting) - ready)
    found = {a: n for a, n in found.items() if a in present}
    by_category = sum(n is None for n in found.values())
    by_tick = sum(isinstance(n, str) for n in found.values())
    log(
        f"{team.list}: {len(found)} new packages to propose"
        + (f" ({by_category} by their desktop category)" if by_category else "")
        + (f" ({by_tick} ticked in the candidates issue)" if by_tick else "")
        + (
            f"; with nixpkgs updated to nixos-unstable {newer['rev'][:12]}"
            if newer
            else ""
        )
        + (f"; not in nixkeeper's nixpkgs yet: {', '.join(waiting)}" if waiting else "")
        + (f"; left out (closed unmerged): {len(rejected)}" if rejected else "")
    )
    for a in sorted(found):
        log(f"  {a} ({why(team, found[a])})")
    if open_pr and open_pr[1] == set(found):
        log(f"  already proposed: {config.NIXKEEPER}#{open_pr[0]['number']}")
        return found
    if not found:
        if open_pr:
            number = open_pr[0]["number"]
            log(f"  nothing new; {config.NIXKEEPER}#{number} stays open")
        return found
    if apply:
        number = publish(github, place, team, found, open_pr, newer)
        log(f"  proposed: https://github.com/{config.NIXKEEPER}/pull/{number}")
    return found
