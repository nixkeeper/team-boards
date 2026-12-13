"""A team's GitHub project board (Projects v2): its items, adding and moving them.

Its columns are its Status field's options.
"""

import urllib.parse

from .config import NIXPKGS

# What the board needs to know of a PR or an issue: whether it's open, when
# it was last active (opened, commented on, reviewed, pushed to), and for a
# PR, what places it in a column (draft, author, labels, reviews and when
# each label was added).
CONTENT = """
  __typename
  ... on Issue {
    id number title issueState: state createdAt
    comments(last: 1) { nodes { createdAt } }
    repository { nameWithOwner }
  }
  ... on PullRequest {
    id number title prState: state merged isDraft createdAt
    comments(last: 1) { nodes { createdAt } }
    commits(last: 1) { nodes { commit { committedDate } } }
    repository { nameWithOwner }
    author { login }
    labels(first: 50) { nodes { name } }
    reviews(last: 20) { nodes { state submittedAt author { login } } }
    timelineItems(itemTypes: [LABELED_EVENT], last: 30) {
      nodes { ... on LabeledEvent { createdAt label { name } } }
    }
  }
"""

ITEMS = f"""
query($org: String!, $number: Int!, $after: String) {{
  organization(login: $org) {{
    projectV2(number: $number) {{
      id
      field(name: "Status") {{
        ... on ProjectV2SingleSelectField {{ id options {{ id name }} }}
      }}
      items(first: 50, after: $after) {{
        pageInfo {{ hasNextPage endCursor }}
        nodes {{
          id isArchived updatedAt createdAt creator {{ login }}
          status: fieldValueByName(name: "Status") {{
            ... on ProjectV2ItemFieldSingleSelectValue {{ name }}
          }}
          content {{ {CONTENT} }}
        }}
      }}
    }}
  }}
}}
"""

# For a PR or issue not on the board: the boards it's on (archived items
# too) and those it was ever taken off ("removed": its timelineItems already
# ask for a PR's labels).
ON_BOARDS = """
  ... on Issue {
    projectItems(first: 50, includeArchived: true) { nodes { project { id } } }
    removed: timelineItems(itemTypes: [REMOVED_FROM_PROJECT_V2_EVENT], first: 50) {
      nodes { ... on RemovedFromProjectV2Event { project { id } } }
    }
  }
  ... on PullRequest {
    projectItems(first: 50, includeArchived: true) { nodes { project { id } } }
    removed: timelineItems(itemTypes: [REMOVED_FROM_PROJECT_V2_EVENT], first: 50) {
      nodes { ... on RemovedFromProjectV2Event { project { id } } }
    }
  }
"""

ADD = """
mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) {
    item { id }
  }
}
"""

SET_STATUS = """
mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $project, itemId: $item, fieldId: $field,
    value: {singleSelectOptionId: $option}
  }) { projectV2Item { id } }
}
"""

# PRs and issues asked about in one query.
BATCH = 25
# The search API's pages: 100 results each, 1,000 in all.
SEARCH_PAGE = 100
SEARCH_PAGES = 10


def state(node):
    """Return a PR's or issue's state (OPEN, CLOSED, MERGED)."""
    return node.get("prState") or node.get("issueState")


def active(node):
    """Return when a PR or issue was last active: opened, commented on,
    reviewed or pushed to. Not its updatedAt: adding it to a board counts
    as an update."""
    times = [node["createdAt"]]
    times += [c["createdAt"] for c in (node.get("comments") or {}).get("nodes", [])]
    for r in (node.get("reviews") or {}).get("nodes", []):
        if r.get("submittedAt"):
            times.append(r["submittedAt"])
    for c in (node.get("commits") or {}).get("nodes", []):
        times.append(c["commit"]["committedDate"])
    return max(times)


def content(node):
    """Return a PR or issue as the board's code uses it, from GraphQL.

    Returns:
        {"kind": "pr" or "issue", "id", "number", "title", "open", "active"
        (active()), and for a PR: "merged", "draft", "author", "labels",
        "labeled" ({label: when last added}), "reviewed" ([when each review
        by someone other than its author was sent])}.
    """
    found = {
        "kind": "pr" if node["__typename"] == "PullRequest" else "issue",
        "id": node["id"],
        "number": node["number"],
        "title": node["title"],
        "open": state(node) == "OPEN",
        "active": active(node),
    }
    if found["kind"] == "pr":
        author = (node.get("author") or {}).get("login")
        labeled = {}
        for e in node["timelineItems"]["nodes"]:
            if e and e.get("label"):
                name = e["label"]["name"]
                labeled[name] = max(labeled.get(name, ""), e["createdAt"])
        found |= {
            "merged": node["merged"],
            "draft": node["isDraft"],
            "author": author,
            "labels": {label["name"] for label in node["labels"]["nodes"]},
            "labeled": labeled,
            "reviewed": [
                r["submittedAt"]
                for r in node["reviews"]["nodes"]
                if r.get("submittedAt")
                and r["state"] != "PENDING"
                and (r.get("author") or {}).get("login") != author
            ],
        }
    return found


def items(github, team):
    """Read a team's board.

    Returns:
        {"id": the board's node id, "status": (the Status field's id,
        {column: option id}), "items": [{"item": its id, "archived",
        "updated", "created", "creator", "status", **content()}]: its
        nixpkgs PRs and issues}.
    """
    found, after = [], None
    while True:
        data = github.graphql(
            ITEMS, {"org": team.org, "number": team.project, "after": after}
        )
        board = (data.get("organization") or {}).get("projectV2")
        if not board:
            raise LookupError(f"no project {team.project} in {team.org}")
        for node in board["items"]["nodes"]:
            c = node.get("content") or {}
            if c.get("__typename") not in ("PullRequest", "Issue"):
                continue
            if c["repository"]["nameWithOwner"] != NIXPKGS:
                continue
            found.append(
                {
                    "item": node["id"],
                    "archived": node["isArchived"],
                    "updated": node["updatedAt"],
                    "created": node["createdAt"],
                    "creator": (node.get("creator") or {}).get("login"),
                    "status": (node.get("status") or {}).get("name"),
                    **content(c),
                }
            )
        page = board["items"]["pageInfo"]
        if not page["hasNextPage"]:
            field = board.get("field") or {}
            options = {o["name"]: o["id"] for o in field.get("options") or []}
            return {
                "id": board["id"],
                "status": (field.get("id"), options),
                "items": found,
            }
        after = page["endCursor"]


def labelled(github, label):
    """Return the numbers of nixpkgs' open PRs and issues with a label."""
    query = urllib.parse.quote(f'repo:{NIXPKGS} is:open label:"{label}"')
    found = set()
    for page in range(1, SEARCH_PAGES + 1):
        answer = github.rest(
            "GET",
            f"/search/issues?q={query}&per_page={SEARCH_PAGE}&page={page}",
        )
        found |= {x["number"] for x in answer["items"]}
        if len(answer["items"]) < SEARCH_PAGE:
            break
    return found


def addable(github, project, numbers):
    """Return the PRs and issues among numbers that can be added to a board.

    That's those still open, not on it (archived on it counts as on it) and
    never taken off it: a person took it off, so it stays off. A removal
    whose board GitHub doesn't name counts as this board's.

    Returns:
        {number: content()}.
    """
    owner, name = NIXPKGS.split("/")
    found = {}
    numbers = sorted(numbers)
    for i in range(0, len(numbers), BATCH):
        batch = numbers[i : i + BATCH]
        fields = "\n".join(
            f"n{n}: issueOrPullRequest(number: {n}) {{ {CONTENT} {ON_BOARDS} }}"
            for n in batch
        )
        query = (
            f'query {{ repository(owner: "{owner}", name: "{name}") {{ {fields} }} }}'
        )
        repo = github.graphql(query)["repository"]
        for n in batch:
            node = repo.get(f"n{n}")
            if not node or state(node) != "OPEN":
                continue
            on = {
                (x.get("project") or {}).get("id")
                for x in node["projectItems"]["nodes"]
            }
            removed = {
                (e.get("project") or {}).get("id") for e in node["removed"]["nodes"]
            }
            if project in on or project in removed or None in removed:
                continue
            found[n] = content(node)
    return found


def add(github, project, content_id):
    """Add a PR or issue (its node id) to a board; return the item's id."""
    data = github.graphql(ADD, {"project": project, "content": content_id})
    return data["addProjectV2ItemById"]["item"]["id"]


def set_status(github, project, item, field, option):
    """Put a board's item in a column (its Status field's option)."""
    github.graphql(
        SET_STATUS,
        {"project": project, "item": item, "field": field, "option": option},
    )
