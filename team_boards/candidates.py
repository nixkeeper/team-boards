"""A team's list candidates: one issue where people tick packages to add.

Each day add-inits looks for packages that seem to be the team's but aren't
on its list: named in the title of a merged nixpkgs PR with the team's
label, in pkgs/by-name with a description in the team's words ("game",
"emulator"), or in the team's category on nixsoftware.org. They're kept
in one issue in this repository, each with two tick boxes, the second one
indented below the first:

    - [ ] `foo`: what it is
      - [ ] not for the list

Ticking the first puts the package in the day's proposal PR, until it's
merged (a PR closed without merging leaves it out, as for any proposal).
Ticking the second means it's never shown again. Decided packages leave the
checklist; what was decided stays in the issue, hidden.
"""

import json
import os
import re
import subprocess
import urllib.parse

from . import config, titles

# The issue's marker, and what was decided, hidden in its body.
MARKER = "<!-- team-boards: candidates {} -->"
STATE = re.compile(r"<!-- team-boards: (accepted|dismissed)=([^ ]*) -->")
# A package's line, and its "not for the list" line below it.
ADD = re.compile(r"^- \[([ xX])\] `([^`]+)`")
DISMISS = re.compile(r"^\s+- \[([ xX])\] not for the list")
NOT_FOR_THE_LIST = "not for the list"

# Descriptions with these words are the team's, unless they say one of
# NOT_WORDS: a terminal emulator, a cloud service's emulator.
NOT_WORDS = re.compile(
    r"terminal emulator|\btty\b|\bvt\d+|\bx?term\b|cloud|\bapi\b|\baws\b|\bgcp\b|"
    r"azure|firebase|\bs3\b|kubernetes|serial|network|bluetooth|keyboard|mouse|"
    r"smart ?card|\btpm\b",
    re.IGNORECASE,
)
DESCRIPTION = re.compile(r'description\s*=\s*"([^"]*)"')

# The most merged labelled PRs read (GitHub's search gives at most 1,000).
SEARCH_PAGE = 100
SEARCH_PAGES = 10
# nixsoftware.org's category, read 100 packages a page, 50 pages at most.
CATALOG_PAGE = 100
CATALOG_PAGES = 50
# The most candidates shown at once; the rest wait for a later day.
MAX_SHOWN = 150

# A nixpkgs' packages (NIXPKGS, a tarball URL), without aliases: the
# description and homepage of each of NAMES (a JSON list).
INFO = """
let
  pkgs = import (builtins.fetchTarball (builtins.getEnv "NIXPKGS")) {
    system = "x86_64-linux";
    config = { allowAliases = false; allowUnfree = true; };
    overlays = [ ];
  };
  inherit (pkgs) lib;
  names = builtins.fromJSON (builtins.getEnv "NAMES");
  get = n:
    let
      p = lib.attrByPath (lib.splitString "." n) null pkgs;
      r = builtins.tryEval {
        d = toString (p.meta.description or "");
        h = toString (lib.toList (p.meta.homepage or ""));
      };
    in
    if r.success then r.value else null;
in
lib.genAttrs names get
"""


def described(root, words):
    """Return the packages in nixpkgs' pkgs/by-name (under root) whose
    description has one of words (a regex), as {name: the word}."""
    by_name = os.path.join(root, "pkgs", "by-name")
    found = {}
    for shard in sorted(os.listdir(by_name)):
        if not os.path.isdir(os.path.join(by_name, shard)):
            continue
        for name in os.listdir(os.path.join(by_name, shard)):
            path = os.path.join(by_name, shard, name, "package.nix")
            if not os.path.exists(path):
                continue
            with open(path, errors="replace") as f:
                m = DESCRIPTION.search(f.read())
            if not m or NOT_WORDS.search(m.group(1)):
                continue
            word = re.search(words, m.group(1), re.IGNORECASE)
            if word:
                found[name] = word.group(0).lower()
    return found


def labelled(github, label):
    """Return the names in the titles of nixpkgs' merged PRs with a label,
    as {name: [PR numbers]}."""
    query = urllib.parse.quote(f'repo:{config.NIXPKGS} is:pr is:merged label:"{label}"')
    found = {}
    for page in range(1, SEARCH_PAGES + 1):
        answer = github.rest(
            "GET",
            f"/search/issues?q={query}&sort=created&order=desc"
            f"&per_page={SEARCH_PAGE}&page={page}",
        )
        for pr in answer["items"]:
            for name in sorted(titles.names(pr["title"])):
                found.setdefault(name, []).append(pr["number"])
        if len(answer["items"]) < SEARCH_PAGE:
            break
    return found


def info(rev, names, exists):
    """Return {name: {"d": description, "h": homepage}} for those of names
    nixpkgs at rev has as packages the channel index lists."""
    present = exists(set(names))
    if not present:
        return {}
    out = subprocess.run(
        ["nix", "eval", "--impure", "--json", "--expr", INFO],
        env={
            **os.environ,
            "NIXPKGS": config.NIXPKGS_TARBALL.format(rev),
            "NAMES": json.dumps(sorted(present)),
        },
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {n: v for n, v in json.loads(out).items() if v is not None}


def catalogued(github, category):
    """Return the packages nixsoftware.org has in a category ("games") for
    nixos-unstable, by attribute path. Its categories come from the
    AppStream data packages install (nixos-appstream-data)."""
    ids = {
        c["name"]: c["id"]
        for c in github.get(f"{config.NIXSOFTWARE}/filters/categories")["data"]
    }
    found = set()
    for page in range(1, CATALOG_PAGES + 1):
        # Each page's own URL: the API's "next" link drops the filters.
        answer = github.get(
            f"{config.NIXSOFTWARE}/packages?channel=unstable"
            f"&category_id={ids[category]}&per_page={CATALOG_PAGE}&page={page}"
        )
        found |= {p["attr_path"] for p in answer["data"]}
        if len(answer["data"]) < CATALOG_PAGE:
            break
    return found


def find(github, team, rev, root, exists):
    """Return the team's candidates, as {name: {"d", "h", "why"}}: every
    package the signals name (listed ones included; review() leaves out
    what it must)."""
    by_pr = labelled(github, team.label) if team.label else {}
    by_words = described(root, team.words) if team.words else {}
    by_catalog = catalogued(github, team.catalog) if team.catalog else set()
    names = {
        n
        for n in set(by_pr) | set(by_words) | by_catalog
        if not n.startswith("nixosTests.")
    }
    found = {}
    for name, v in info(rev, names, exists).items():
        why = []
        if name in by_pr:
            prs = sorted(set(by_pr[name]), reverse=True)[:3]
            shown = ", ".join(f"{config.NIXPKGS}#{n}" for n in prs)
            why.append(f"named in {shown} (labelled)")
        if name in by_words:
            why.append(f"its description says “{by_words[name]}”")
        if name in by_catalog:
            why.append(f"nixsoftware.org lists it under {team.catalog}")
        found[name] = {
            "d": " ".join(v["d"].split()),
            "h": v["h"],
            "why": "; ".join(why),
        }
    return found


def parse(body):
    """Return what an issue's body says.

    Returns:
        (accepted, dismissed, ticked to add, ticked not for the list,
        shown): the first two from its hidden state, the others from its
        tick boxes; shown is every package in its checklist.
    """
    state = {k: set(filter(None, v.split(","))) for k, v in STATE.findall(body or "")}
    add, dismiss, shown = set(), set(), set()
    name = None
    for line in (body or "").splitlines():
        if m := ADD.match(line):
            name = m.group(2)
            shown.add(name)
            if m.group(1) != " ":
                add.add(name)
        elif (m := DISMISS.match(line)) and name and m.group(1) != " ":
            dismiss.add(name)
    return (
        state.get("accepted", set()),
        state.get("dismissed", set()),
        add,
        dismiss,
        shown,
    )


def render(team, candidates, accepted, dismissed):
    """Return the issue's body: its checklist of candidates, then what was
    decided, hidden."""
    lines = [
        f"Packages that look like the {team.list} team's but aren't on "
        f"[its list](https://github.com/{config.NIXKEEPER}/blob/main/"
        f"package-lists/{team.list}.nix). Updated daily by add-inits.",
        "",
        "- Tick a package to add it: it goes in the next proposal PR to "
        f"{config.NIXKEEPER} (daily, 06:15 UTC).",
        f"- Tick **{NOT_FOR_THE_LIST}** below it to leave it out for good.",
        "",
        "Decided packages leave this list.",
        "",
    ]
    if not candidates:
        lines.append("Nothing to review.")
    for name in sorted(candidates)[:MAX_SHOWN]:
        c = candidates[name]
        home = f" ([homepage]({c['h'].split()[0]}))" if c["h"] else ""
        lines += [
            f"- [ ] `{name}`: {c['d'] or 'no description'}{home}  ",
            f"  _{c['why']}_",
            f"  - [ ] {NOT_FOR_THE_LIST}",
        ]
    if len(candidates) > MAX_SHOWN:
        lines += ["", f"{len(candidates) - MAX_SHOWN} more after these are decided."]
    lines += [
        "",
        f"<!-- team-boards: accepted={','.join(sorted(accepted))} -->",
        f"<!-- team-boards: dismissed={','.join(sorted(dismissed))} -->",
        MARKER.format(team.list),
    ]
    return "\n".join(lines) + "\n"


def issue(github, team):
    """Return the team's open candidates issue, or None."""
    marker = MARKER.format(team.list)
    for page in range(1, 11):
        found = github.rest(
            "GET",
            f"/repos/{config.HOME}/issues?state=open&per_page=100&page={page}",
        )
        for i in found:
            if marker in (i.get("body") or "") and "pull_request" not in i:
                return i
        if len(found) < 100:
            return None
    return None


def review(github, team, listed, skip, rejected, apply, log, find_them):
    """Read the team's candidates issue, then write it again with today's.

    Args:
        listed: The list's attributes.
        skip: Names never shown (the team's ignored, those proposed anyway).
        rejected: Names whose proposal PR was closed without merging.
        find_them: Returns the candidates, as find() does.

    Returns:
        {name: the issue ("nixkeeper/team-boards#3")}: the ticked packages,
        to propose.
    """
    current = issue(github, team)
    accepted, dismissed, add, dismiss, shown = parse(current and current["body"])
    both = add & dismiss
    if both:
        log(f"  both boxes ticked, left as they are: {', '.join(sorted(both))}")
    lowered = {a.lower() for a in listed}
    accepted = (accepted | (add - both)) - {a for a in accepted if a.lower() in lowered}
    dismissed |= (dismiss - both) | (accepted & rejected)
    accepted -= rejected
    candidates = {
        n: c
        for n, c in find_them().items()
        if n.lower() not in lowered
        and n not in skip
        and n not in accepted
        and n not in dismissed
    }
    # A package already shown keeps its place, even once it's no longer found.
    new = set(candidates) - shown
    log(
        f"{team.list}: candidates issue: {len(accepted)} ticked to add, "
        f"{len(dismissed)} left out, {len(candidates)} to review ({len(new)} new)"
    )
    body = render(team, candidates, accepted, dismissed)
    where = f"{config.HOME}#{current['number']}" if current else None
    if not current and not candidates:
        return {}  # no issue, and nothing to open one for
    if apply and (not current or body != current["body"]):
        if current:
            # Not over a change made since it was read: it's read again tomorrow.
            again = github.rest(
                "GET", f"/repos/{config.HOME}/issues/{current['number']}"
            )
            if again["body"] != current["body"]:
                log("  the issue changed while this ran: left for tomorrow")
            else:
                github.rest(
                    "PATCH",
                    f"/repos/{config.HOME}/issues/{current['number']}",
                    {"body": body},
                )
        else:
            made = github.rest(
                "POST",
                f"/repos/{config.HOME}/issues",
                {"title": f"{team.list.capitalize()} list: candidates", "body": body},
            )
            where = f"{config.HOME}#{made['number']}"
        log(f"  updated: https://github.com/{where.replace('#', '/issues/')}")
    return {a: where for a in accepted}
