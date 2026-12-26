"""A team's list candidates: one issue where people tick packages to add.

Each day add-inits looks for packages that seem to be the team's but aren't
on its list: named in the title of a merged nixpkgs PR with the team's
label, with a description in the team's words ("game", "emulator"), in the
team's category on nixsoftware.org, or listed on osgameclones.com. They're
kept in one issue in this repository, each with two tick boxes, the second
one indented below the first:

    - [ ] `foo`: what it is
      - [ ] not for the list

Ticking the first puts the package in the day's proposal PR, until it's
merged (a PR closed without merging leaves it out, as for any proposal).
Ticking the second means it's never shown again. Decided packages leave the
checklist; what was decided stays in the issue, hidden.
"""

import glob
import gzip
import json
import os
import re
import subprocess
import urllib.parse

from . import config, titles
from .github import Unavailable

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
# Hosts whose repositories are at host/owner/name.
CODE_HOSTS = {
    "bitbucket.org",
    "codeberg.org",
    "git.sr.ht",
    "github.com",
    "gitlab.com",
    "sourceforge.net",
}
# osgameclones.com's types of games, as said before the original's name.
CLONE_KINDS = {
    "clone": "a clone of",
    "official": "an official release of",
    "remake": "a remake of",
    "similar": "similar to",
    "tool": "a tool for",
}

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


def tool(root, package, args, data=None):
    """Return what one of nixpkgs' programs prints, run with Nix.

    Args:
        root: nixpkgs' source.
        package: The program's package.
        args: Its arguments.
        data: Its standard input, as bytes.
    """
    return subprocess.run(
        ["nix", "run", "--file", root, package, "--", *args],
        input=data,
        check=True,
        stdout=subprocess.PIPE,
    ).stdout


def channel(github, root):
    """Return nixos-unstable's packages outside package sets, as {name:
    their meta}, from the channel's index."""
    index = tool(root, "brotli", ["-dc"], github.get_bytes(config.CHANNEL_INDEX))
    return {
        name: p.get("meta") or {}
        for name, p in json.loads(index)["packages"].items()
        if "." not in name
    }


def described(packages, words):
    """Return the packages (channel()'s) whose description has one of words
    (a regex), as {name: the word}."""
    found = {}
    for name, meta in packages.items():
        description = meta.get("description") or ""
        if NOT_WORDS.search(description):
            continue
        if word := re.search(words, description, re.IGNORECASE):
            found[name] = word.group(0).lower()
    return found


def games(root):
    """Return osgameclones.com's games, as its data has them: name, type,
    originals (the games they're made after), repo, url.

    Raises:
        Unavailable: Its data has none, so its layout changed.
    """
    data = subprocess.run(
        [
            "nix",
            "eval",
            "--impure",
            "--raw",
            "--expr",
            f'builtins.fetchTarball "{config.GAME_CLONES}"',
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    files = sorted(glob.glob(os.path.join(data, "games", "*.yaml")))
    if not files:
        raise Unavailable("osgameclones: no games/*.yaml")
    # One JSON list a file, one after the other.
    text = tool(root, "yq-go", ["-o=json", "-I=0", ".", *files]).decode()
    return [game for line in text.splitlines() if line for game in json.loads(line)]


def link(url):
    """Return a URL in one form, to compare: without its scheme, "www." and
    query, and only the repository of a page in one (on GitLab it can be in
    groups in groups, and its pages are under /-/). None for a code host's
    own pages (github.com/someone)."""
    url = re.sub(r"^\w+://(www\.)?", "", (url or "").strip().lower())
    parts = re.split(r"[?#]", url)[0].rstrip("/").split("/")
    if parts[0] in CODE_HOSTS:
        if len(parts) < 3:
            return None
        if parts[0] != "gitlab.com":
            parts = parts[:3]
        elif "-" in parts:
            parts = parts[: parts.index("-")]
    return "/".join(parts).removesuffix(".git") or None


def links(value):
    """Return the links in a field that has one URL, a list of them or none."""
    urls = value if isinstance(value, list) else [value]
    return {found for url in urls if (found := link(url))}


def cloned(packages, sources, listed_games):
    """Return the packages osgameclones.com lists, as {name: its game}.

    A package is a game's when its source is the game's repository, or its
    homepage is that repository or the game's site, unless other games have
    the same one (a page of many small games). Never by name alone: age,
    lix and pacman are games there too.

    Args:
        packages: channel()'s.
        sources: {package: its source's repository, a URL or None}.
        listed_games: games()'s.
    """
    by_repo, by_link = {}, {}
    for game in listed_games:
        repos = links(game.get("repo"))
        for repo in repos:
            by_repo.setdefault(repo, game)
        for where in repos | links(game.get("url")):
            by_link.setdefault(where, []).append(game)
    found = {}
    for name, meta in packages.items():
        game = by_repo.get(link(sources.get(name)))
        for home in sorted(links(meta.get("homepage"))):
            if not game and len(by_link.get(home, ())) == 1:
                game = by_link[home][0]
        if game:
            found[name] = game
    return found


def plain(text):
    """Return a game's name without what Markdown or GitHub would act on."""
    return " ".join(re.sub(r"[^\w\s.,:;'&!?()+/-]|_", " ", str(text)).split())


def as_clone(game):
    """Return what osgameclones.com says of a game: "a remake of Tyrian". Of
    many originals (ScummVM has hundreds), it names the first two."""
    kind = CLONE_KINDS.get(game.get("type"), "made after")
    names = [plain(o) for o in game.get("originals") or []]
    if not names:
        return "a game"
    if len(names) > 3:
        names = [*names[:2], f"{len(names) - 2} others"]
    return f"{kind} {', '.join(names[:-1])}{' and ' if names[1:] else ''}{names[-1]}"


def source_repos(github):
    """Return {package: its source's repository, a URL or None}, from
    digest-versions."""
    index = json.loads(gzip.decompress(github.get_bytes(config.SOURCES_URL)))
    return {
        name: (p.get("src") or {}).get("gitRepoUrl")
        for name, p in index["packages"].items()
    }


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


def find(github, team, rev, root, exists, log=print):
    """Find the team's candidates: every package the sources name (listed
    ones included; review() leaves out what it must).

    A source that can't be read, or whose layout changed, is left out and
    said: the others, and the day's proposals, don't depend on it. So is one
    that gives nothing: each always has some, listed ones included.

    Returns:
        ({name: {"d", "h", "why"}}, the names of the sources left out).
    """
    missing = []

    def read(source, get):
        try:
            if found := get():
                return found
            raise Unavailable("nothing in it")
        except Exception as e:  # whatever is wrong with it
            said = " ".join(f"{type(e).__name__}: {e}".split())[:200]
            log(f"::warning::{source} couldn't be read: {said}")
            missing.append(source)
            return {}

    by_pr, packages, by_words, by_catalog, by_clones = {}, {}, {}, {}, {}
    if team.label:
        by_pr = read("GitHub's labelled PRs", lambda: labelled(github, team.label))
    if team.words or team.clones:
        packages = read("nixos-unstable's index", lambda: channel(github, root))
    if team.words and packages:
        by_words = read(
            "nixos-unstable's descriptions", lambda: described(packages, team.words)
        )
    if team.clones and packages:
        # Without the repositories, homepages still find some.
        sources = read("digest-versions", lambda: source_repos(github))
        by_clones = read(
            "osgameclones.com",
            lambda: {
                name: as_clone(game)
                for name, game in cloned(packages, sources, games(root)).items()
            },
        )
    if team.catalog:
        by_catalog = read("nixsoftware.org", lambda: catalogued(github, team.catalog))
    names = {
        n
        for n in {*by_pr, *by_words, *by_catalog, *by_clones}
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
        if name in by_clones:
            why.append(f"osgameclones.com lists it as {by_clones[name]}")
        found[name] = {
            "d": " ".join(v["d"].split()),
            "h": v["h"],
            "why": "; ".join(why),
        }
    return found, missing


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


def entries(body):
    """Return the checklist's packages as written, as {name: its lines}."""
    found, name = {}, None
    for line in (body or "").splitlines():
        if m := ADD.match(line):
            name = m.group(2)
            found[name] = []
        elif not line.startswith("  "):
            name = None
        if name:
            found[name].append(line)
    return found


def entry(name, candidate):
    """Return a candidate's lines in the checklist."""
    home = f" ([homepage]({candidate['h'].split()[0]}))" if candidate["h"] else ""
    return [
        f"- [ ] `{name}`: {candidate['d'] or 'no description'}{home}  ",
        f"  _{candidate['why']}_",
        f"  - [ ] {NOT_FOR_THE_LIST}",
    ]


def render(team, candidates, accepted, dismissed, kept=None, missing=()):
    """Return the issue's body: its checklist of candidates, then what was
    decided, hidden.

    Args:
        kept: Packages to leave as they were written, as entries() has them.
        missing: The sources that couldn't be read, to say so.
    """
    kept = kept or {}
    shown = {**kept, **{n: entry(n, c) for n, c in candidates.items()}}
    # Those kept first: one cut here would be forgotten.
    first = sorted(shown, key=lambda n: (n not in kept, n))[:MAX_SHOWN]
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
    if missing:
        lines += [
            f"Couldn't be read in the last run: {', '.join(missing)}. The "
            "packages already here stay until it can.",
            "",
        ]
    if not shown:
        lines.append("Nothing to review.")
    for name in sorted(first):
        lines += shown[name]
    if len(shown) > MAX_SHOWN:
        lines += ["", f"{len(shown) - MAX_SHOWN} more after these are decided."]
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
        find_them: Returns the candidates and the sources left out, as
            find() does.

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
    found, missing = find_them()

    def undecided(packages):
        return {
            n: v
            for n, v in packages.items()
            if n.lower() not in lowered
            and n not in skip
            and n not in accepted
            and n not in dismissed
        }

    candidates = undecided(found)
    # With a source missing, its packages are no longer found: those shown stay.
    kept = undecided(entries(current and current["body"])) if missing else {}
    new = set(candidates) - shown
    log(
        f"{team.list}: candidates issue: {len(accepted)} ticked to add, "
        f"{len(dismissed)} left out, {len(candidates)} to review ({len(new)} new)"
    )
    body = render(team, candidates, accepted, dismissed, kept, missing)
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
