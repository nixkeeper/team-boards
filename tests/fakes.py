"""A GitHub of the tests' making."""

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


def item(number, title, status="📋 Backlog", merged=False, archived=False):
    """Return a board item as GraphQL gives it."""
    return {
        "isArchived": archived,
        "status": {"name": status} if status else None,
        "content": {
            "__typename": "PullRequest",
            "number": number,
            "title": title,
            "merged": merged,
            "repository": {"nameWithOwner": "NixOS/nixpkgs"},
        },
    }


def pr_state(n, state="OPEN", on=(), removed=()):
    """Return a PR as board.addable asks for it."""
    return {
        "id": f"PR_{n}",
        "state": state,
        "projectItems": {"nodes": [{"project": {"id": p}} for p in on]},
        "timelineItems": {"nodes": [{"project": p and {"id": p}} for p in removed]},
    }


class FakeGitHub:
    def __init__(self, digest=None, items=(), prs=None, pulls=(), text=LIST):
        self.digest = digest
        self.items = list(items)
        self.prs = prs or {}  # number: pr_state(...)
        self.pulls = list(pulls)  # the bot's PRs to nixkeeper
        self.text = text
        self.added = []
        self.calls = []

    def get(self, url):
        assert url == config.DIGEST_URL, url
        return self.digest

    def get_text(self, url):
        assert url == config.list_url("gaming"), url
        return self.text

    def graphql(self, query, variables=None):
        if "addProjectV2ItemById" in query:
            self.added.append(variables["content"])
            return {}
        if "organization" in query:
            return {
                "organization": {
                    "projectV2": {
                        "id": "BOARD",
                        "items": {
                            "nodes": self.items,
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        },
                    }
                }
            }
        repo = {}
        for key in query.split("p")[1:]:
            head = key.split(":", 1)[0]
            if head.isdigit() and int(head) in self.prs:
                repo[f"p{head}"] = self.prs[int(head)]
        return {"repository": repo}

    def rest(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/user":
            return {"login": "bot"}
        if path.startswith(f"/repos/{config.NIXKEEPER}/pulls?"):
            return self.pulls
        if path.endswith("/git/ref/heads/main"):
            return {"object": {"sha": "MAIN"}}
        if path.endswith("/git/ref/heads/team-boards/gaming"):
            raise Unavailable("404", 404)
        if "/contents/" in path and method == "GET":
            import base64

            return {
                "content": base64.b64encode(self.text.encode()).decode(),
                "sha": "F",
            }
        if method == "POST" and path.endswith("/pulls"):
            return {"number": 7}
        return {}
