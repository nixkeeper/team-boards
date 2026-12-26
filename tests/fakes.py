"""A GitHub of the tests' making."""

import base64
import json
import re

from team_boards import config
from team_boards.github import Unavailable

LIST = """[
  # keep-sorted start
  "abuse"
  "joycond"
  "wesnoth"
  # keep-sorted end
]
"""

COLUMNS = {name: f"OPT_{key}" for key, name in vars(config.Columns()).items()}


def pr(n, title="wesnoth: 1 -> 2", **kw):
    """Return a PR as GraphQL gives it (kw: state, merged, draft, author,
    labels, labeled {label: when}, reviews [(login, when)], created,
    commented, committed)."""
    return {
        "__typename": "PullRequest",
        "id": f"PR_{n}",
        "number": n,
        "title": title,
        "createdAt": kw.get("created", "2026-11-01T00:00:00Z"),
        "comments": {
            "nodes": [{"createdAt": kw["commented"]}] if "commented" in kw else []
        },
        "commits": {
            "nodes": [{"commit": {"committedDate": kw["committed"]}}]
            if "committed" in kw
            else []
        },
        "prState": kw.get("state", "OPEN"),
        "merged": kw.get("merged", False),
        "isDraft": kw.get("draft", False),
        "repository": {"nameWithOwner": "NixOS/nixpkgs"},
        "author": {"login": kw.get("author", "someone")},
        "labels": {"nodes": [{"name": n} for n in kw.get("labels", ())]},
        "reviews": {
            "nodes": [
                {"state": "COMMENTED", "submittedAt": at, "author": {"login": who}}
                for who, at in kw.get("reviews", ())
            ]
        },
        "timelineItems": {
            "nodes": [
                {"createdAt": at, "label": {"name": name}}
                for name, at in kw.get("labeled", {}).items()
            ]
        },
    }


def issue(
    n,
    title="wesnoth: crashes",
    state="OPEN",
    created="2026-11-01T00:00:00Z",
    commented=None,
):
    """Return an issue as GraphQL gives it."""
    return {
        "__typename": "Issue",
        "id": f"I_{n}",
        "number": n,
        "title": title,
        "issueState": state,
        "createdAt": created,
        "comments": {"nodes": [{"createdAt": commented}] if commented else []},
        "repository": {"nameWithOwner": "NixOS/nixpkgs"},
    }


def item(
    content,
    status="📋 Backlog",
    updated="2026-12-01T00:00:00Z",
    archived=False,
    created="2026-12-01T00:00:00Z",
    creator="someone",
):
    """Return a board item as GraphQL gives it."""
    return {
        "id": f"ITEM_{content['number']}",
        "isArchived": archived,
        "updatedAt": updated,
        "createdAt": created,
        "creator": {"login": creator},
        "status": {"name": status} if status else None,
        "content": content,
    }


def on_boards(content, on=(), removed=()):
    """Return a PR or issue as board.addable asks for it."""
    nodes = {"nodes": [{"project": p and {"id": p}} for p in removed]}
    on_nodes = {"nodes": [{"project": {"id": p}} for p in on]}
    return {**content, "projectItems": on_nodes, "removed": nodes}


# nixkeeper's flake.lock, as Nix writes it.
LOCK = (
    json.dumps(
        {
            "nodes": {
                "nixpkgs": {
                    "locked": {"rev": "old", "lastModified": 1, "type": "github"},
                    "original": {"ref": "nixos-unstable", "type": "github"},
                },
                "root": {"inputs": {"nixpkgs": "nixpkgs"}},
            },
            "root": "root",
            "version": 7,
        },
        indent=2,
        sort_keys=True,
    )
    + "\n"
)


class FakeGitHub:
    def __init__(
        self,
        prs=(),
        issues=(),
        items=(),
        nodes=None,
        pulls=(),
        text=LIST,
        at=None,
        labelled=(),
        merged=(),
        here=(),
    ):
        at = at or "2026-12-13T11:00:00Z"
        self.files = {
            config.PRS_URL: {"generatedAt": at, "prs": list(prs)},
            config.ISSUES_URL: {"generatedAt": at, "issues": list(issues)},
        }
        self.items = list(items)
        self.nodes = nodes or {}  # number: on_boards(...)
        self.pulls = list(pulls)  # the bot's PRs to nixkeeper
        self.text = text
        self.added = []
        self.statuses = []
        self.calls = []
        self.fork = True  # the token's account has a fork of nixkeeper
        self.labelled = list(labelled)  # numbers with the team's label
        self.merged = list(merged)  # (number, title): merged, with the label
        self.here = list(here)  # this repository's open issues

    def get(self, url):
        return self.files[url]

    def get_bytes(self, url):
        return self.files[url]

    def get_text(self, url):
        assert url == config.list_url("gaming"), url
        return self.text

    def graphql(self, query, variables=None):
        if "addProjectV2ItemById" in query:
            self.added.append(variables["content"])
            return {
                "addProjectV2ItemById": {"item": {"id": f"NEW_{variables['content']}"}}
            }
        if "updateProjectV2ItemFieldValue" in query:
            self.statuses.append((variables["item"], variables["option"]))
            return {}
        if "organization" in query:
            return {
                "organization": {
                    "projectV2": {
                        "id": "BOARD",
                        "field": {
                            "id": "STATUS",
                            "options": [
                                {"id": i, "name": n} for n, i in COLUMNS.items()
                            ],
                        },
                        "items": {
                            "nodes": self.items,
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        },
                    }
                }
            }
        asked = [int(n) for n in re.findall(r"\bn(\d+): issueOrPullRequest", query)]
        return {
            "repository": {f"n{n}": self.nodes[n] for n in asked if n in self.nodes}
        }

    def rest(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/user":
            return {"login": "bot"}
        if path.startswith("/search/issues?"):
            assert "6.topic%3A%20games" in path, path
            if "is%3Amerged" in path:
                return {"items": [{"number": n, "title": t} for n, t in self.merged]}
            return {"items": [{"number": n} for n in self.labelled]}
        if path.startswith(f"/repos/{config.HOME}/issues?"):
            return self.here
        if path.startswith(f"/repos/{config.HOME}/issues/"):
            number = int(path.rsplit("/", 1)[1])
            found = next(i for i in self.here if i["number"] == number)
            if method == "PATCH":
                found["body"] = body["body"]
            return found
        if path == f"/repos/{config.HOME}/issues" and method == "POST":
            self.here.append({"number": 3, **body})
            return {"number": 3}
        if path == "/repos/bot/nixkeeper":
            if not self.fork:
                raise Unavailable("404", 404)
            return {
                "full_name": "bot/nixkeeper",
                "parent": {"full_name": config.NIXKEEPER},
            }
        if path.startswith(f"/repos/{config.NIXKEEPER}/pulls?"):
            return self.pulls
        if path.endswith("/git/ref/heads/main"):
            return {"object": {"sha": "MAIN"}}
        if path.endswith("/git/ref/heads/team-boards/gaming"):
            raise Unavailable("404", 404)
        if "/contents/flake.lock" in path and method == "GET":
            return {"content": base64.b64encode(LOCK.encode()).decode(), "sha": "L"}
        if "/contents/" in path and method == "GET":
            return {
                "content": base64.b64encode(self.text.encode()).decode(),
                "sha": "F",
            }
        if method == "POST" and path.endswith("/pulls"):
            return {"number": 7}
        return {}
