import unittest
from datetime import UTC, datetime

from team_boards import add_prs, config
from tests.fakes import FakeGitHub, item, pr_state

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
TEAM = config.TEAMS["gaming"]


def digest(*prs, at="2026-12-13T11:00:00Z"):
    return {
        "generatedAt": at,
        "prs": [{"n": n, "title": t, "packages": p} for n, t, p in prs],
    }


class AddPRs(unittest.TestCase):
    def run_it(self, github, apply=True):
        return add_prs.run(github, TEAM, apply=apply, now=NOW, log=lambda *_: None)

    def test_the_teams_prs(self):
        github = FakeGitHub(
            digest(
                (1, "wesnoth: 1.18 -> 1.19", ["wesnoth"]),
                (2, "Joycond: fix pairing", ["joycond"]),  # every package touched
                (3, "treewide: use hash", ["abuse", "zlib"]),  # not only the team's
                (4, "zlib: 1 -> 2", ["zlib"]),
                (5, "Wesnoth: fix build", []),  # any case
            ),
            prs={n: pr_state(n) for n in (1, 2, 3, 4, 5)},
        )
        self.assertEqual(self.run_it(github), [1, 2, 5])
        self.assertEqual(github.added, ["PR_1", "PR_2", "PR_5"])

    def test_not_twice_and_not_after_a_removal(self):
        github = FakeGitHub(
            digest(
                (1, "wesnoth: a", []),
                (2, "wesnoth: b", []),
                (3, "wesnoth: c", []),
                (4, "wesnoth: d", []),
                (5, "wesnoth: e", []),
            ),
            items=[item(1, "wesnoth: a")],
            prs={
                2: pr_state(2, on=["BOARD"]),  # archived there
                3: pr_state(3, removed=["BOARD"]),
                4: pr_state(4, state="CLOSED"),
                5: pr_state(5, on=["OTHER"], removed=["OTHER"]),
            },
        )
        self.assertEqual(self.run_it(github), [5])

    def test_a_dry_run_adds_nothing(self):
        github = FakeGitHub(digest((1, "wesnoth: a", [])), prs={1: pr_state(1)})
        self.assertEqual(self.run_it(github, apply=False), [1])
        self.assertEqual(github.added, [])

    def test_at_most_max_adds(self):
        many = [(n, "wesnoth: x", []) for n in range(1, config.MAX_ADDS + 6)]
        github = FakeGitHub(digest(*many), prs={n: pr_state(n) for n, _, _ in many})
        self.assertEqual(len(self.run_it(github)), config.MAX_ADDS)

    def test_an_old_digest(self):
        github = FakeGitHub(digest((1, "wesnoth: a", []), at="2026-12-12T00:00:00Z"))
        with self.assertRaises(ValueError):
            self.run_it(github)
