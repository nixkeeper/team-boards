"""What nixpkgs PR titles say: the packages they're about, and new packages.

nixpkgs titles a PR after what it changes: "foo: 1.0 -> 1.1",
"foo, bar: fix build", "foo{,-unwrapped}: ...", and "foo: init at 1.0" for
a new package. A title can name several changes, separated by ";".
"""

import re

# Tags before a title: "[26.05] ", "[WIP] ", "[Backport release-26.05] ".
TAGS = re.compile(r"^(?:\s*\[[^\]]*\]\s*)+")
# What a change is about: names before its ":".
HEAD = re.compile(r"^\s*([\w.+{},\s-]+?)\s*:")
# A long list cut short ("a, b, c and 6 more: ..."): a mass change.
MORE = re.compile(r"\band \d+ more\b")
# A new package.
INIT = re.compile(r"^\s*init at\b", re.IGNORECASE)
# One {a,b} group in a name.
BRACES = re.compile(r"^(.*?)\{([^{}]*)\}(.*)$")


def expand(name):
    """Return the names a name with {a,b} groups stands for.

    "opennox{,-hd,-server}" gives opennox, opennox-hd, opennox-server.
    """
    m = BRACES.match(name)
    if not m:
        return [name]
    before, options, after = m.groups()
    return [n for o in options.split(",") for n in expand(before + o + after)]


def split(head):
    """Split a change's names at its commas, not those inside {}."""
    parts, depth, start = [], 0, 0
    for i, c in enumerate(head):
        depth += {"{": 1, "}": -1}.get(c, 0)
        if c == "," and depth == 0:
            parts.append(head[start:i])
            start = i + 1
    return [*parts, head[start:]]


def changes(title):
    """Return each change a title names, as (names, what it does).

    Returns:
        [(names, rest)]: names is a list of names, expanded; rest is the
        text after the ":". A change that cuts its list short ("and 6
        more") is left out.
    """
    found = []
    for part in TAGS.sub("", title or "").split(";"):
        m = HEAD.match(part)
        if not m or MORE.search(m.group(1)):
            continue
        names = []
        for name in split(m.group(1)):
            name = name.strip()
            if name and " " not in name:
                names.extend(expand(name))
        if names:
            found.append((names, part[m.end() :]))
    return found


def names(title):
    """Return the names a title is about."""
    return {n for found, _ in changes(title) for n in found}


def inits(title):
    """Return the names a title adds ("foo: init at 1.0")."""
    return [n for found, rest in changes(title) if INIT.match(rest) for n in found]
