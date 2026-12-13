"""nixkeeper's package lists: reading them, and adding attributes.

A list is a Nix file of quoted attribute names (package-lists/gaming.nix),
kept sorted between "# keep-sorted start" and "# keep-sorted end".
"""

import re

NAME = re.compile(r'^\s*"([^"]+)"\s*$')
START = "# keep-sorted start"
END = "# keep-sorted end"


def attrs(text):
    """Return the attributes a list names."""
    return {m.group(1) for line in text.splitlines() if (m := NAME.match(line))}


def add(text, new):
    """Return a list's text with new attributes added, in order.

    Raises:
        ValueError: The list has no keep-sorted block.
    """
    lines = text.splitlines(keepends=True)
    try:
        start = next(i for i, line in enumerate(lines) if START in line)
        end = next(i for i, line in enumerate(lines) if END in line)
    except StopIteration:
        raise ValueError("the list has no keep-sorted block") from None
    block = lines[start + 1 : end]
    indent = re.match(r"\s*", block[0]).group(0) if block else "  "
    names = {m.group(1) for line in block if (m := NAME.match(line))}
    names |= set(new)
    # keep-sorted's order: byte order, as Python's for these names.
    block = [f'{indent}"{n}"\n' for n in sorted(names)]
    return "".join(lines[: start + 1] + block + lines[end:])
