"""A team's GitHub project board (Projects v2): its items, and adding PRs."""

from .config import NIXPKGS

ITEMS = """
query($org: String!, $number: Int!, $after: String) {
  organization(login: $org) {
    projectV2(number: $number) {
      id
      items(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isArchived
          status: fieldValueByName(name: "Status") {
            ... on ProjectV2ItemFieldSingleSelectValue { name }
          }
          content {
            __typename
            ... on PullRequest {
              number title merged
              repository { nameWithOwner }
            }
          }
        }
      }
    }
  }
}
"""

# For each PR: its node id, whether it's open, the boards it's on (archived
# items too) and the boards it was ever removed from.
PR_FIELDS = """
  id state
  projectItems(first: 50, includeArchived: true) { nodes { project { id } } }
  timelineItems(itemTypes: [REMOVED_FROM_PROJECT_V2_EVENT], first: 50) {
    nodes { ... on RemovedFromProjectV2Event { project { id } } }
  }
"""

ADD = """
mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) {
    item { id }
  }
}
"""

# PRs asked about in one query.
BATCH = 50


def items(github, team):
    """Read a team's board.

    Returns:
        (the board's node id, [{"number", "title", "merged", "status",
        "archived"}]: its nixpkgs PRs).
    """
    found, after, project = [], None, None
    while True:
        data = github.graphql(
            ITEMS, {"org": team.org, "number": team.project, "after": after}
        )
        board = (data.get("organization") or {}).get("projectV2")
        if not board:
            raise LookupError(f"no project {team.project} in {team.org}")
        project = board["id"]
        for node in board["items"]["nodes"]:
            content = node.get("content") or {}
            if content.get("__typename") != "PullRequest":
                continue
            if content["repository"]["nameWithOwner"] != NIXPKGS:
                continue
            found.append(
                {
                    "number": content["number"],
                    "title": content["title"],
                    "merged": content["merged"],
                    "status": (node.get("status") or {}).get("name"),
                    "archived": node["isArchived"],
                }
            )
        page = board["items"]["pageInfo"]
        if not page["hasNextPage"]:
            return project, found
        after = page["endCursor"]


def addable(github, project, numbers):
    """Return the PRs among numbers that can be added to a board.

    That's those still open, not on it (archived on it counts as on it) and
    never removed from it: a person took it off, so it stays off. A removal
    whose board GitHub doesn't name counts as this board's.

    Returns:
        {number: the PR's node id}.
    """
    owner, name = NIXPKGS.split("/")
    found = {}
    numbers = sorted(numbers)
    for i in range(0, len(numbers), BATCH):
        batch = numbers[i : i + BATCH]
        fields = "\n".join(
            f"p{n}: pullRequest(number: {n}) {{{PR_FIELDS}}}" for n in batch
        )
        query = (
            f'query {{ repository(owner: "{owner}", name: "{name}") {{ {fields} }} }}'
        )
        repo = github.graphql(query)["repository"]
        for n in batch:
            pr = repo.get(f"p{n}")
            if not pr or pr["state"] != "OPEN":
                continue
            on = {
                (x.get("project") or {}).get("id") for x in pr["projectItems"]["nodes"]
            }
            removed = {
                (e.get("project") or {}).get("id") for e in pr["timelineItems"]["nodes"]
            }
            if project in on or project in removed or None in removed:
                continue
            found[n] = pr["id"]
    return found


def add(github, project, content):
    """Add a PR (its node id) to a board."""
    github.graphql(ADD, {"project": project, "content": content})
