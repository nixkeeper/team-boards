import unittest
from datetime import UTC, datetime

from team_boards import config, sync
from tests.fakes import COLUMNS, FakeGitHub, issue, item, on_boards, pr

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
TEAM = config.TEAMS["gaming"]
C = TEAM.columns


def digest_pr(n, title, packages=()):
    return {"n": n, "title": title, "packages": list(packages)}


def run_it(github, apply=True, backfill=False, relegate_old=False):
    return sync.run(
        github,
        TEAM,
        apply=apply,
        now=NOW,
        backfill=backfill,
        relegate_old=relegate_old,
        log=lambda *_: None,
    )


class Choosing(unittest.TestCase):
    LISTED = {"wesnoth", "joycond", "abuse"}

    def test_prs(self):
        def teams(title, packages=()):
            return sync.is_teams_pr(digest_pr(1, title, packages), self.LISTED)

        self.assertTrue(teams("wesnoth: 1.18 -> 1.19"))
        self.assertTrue(teams("Wesnoth: fix build"))
        self.assertTrue(teams("Joycond: fix pairing", ["joycond"]))
        self.assertFalse(teams("treewide: use hash", ["abuse", "zlib"]))
        self.assertFalse(teams("zlib: 1 -> 2", ["zlib"]))

    def test_issues(self):
        def teams(title):
            return sync.is_teams_issue({"n": 1, "title": title}, self.LISTED)

        self.assertTrue(teams("wesnoth: crashes on start"))
        self.assertTrue(teams("Build failure: wesnoth"))
        self.assertTrue(teams("Update Request: abuse 1.0 → 1.1"))
        self.assertFalse(teams("libc: purity problems"))
        self.assertFalse(teams("Build failure: wesnoth-devel"))


class Columns(unittest.TestCase):
    def content(self, **kw):
        from team_boards.board import content

        return content(pr(1, **kw))

    def test_first_column(self):
        self.assertEqual(sync.first_column(self.content()), "backlog")
        self.assertEqual(sync.first_column(self.content(draft=True)), "drafts")
        self.assertEqual(
            sync.first_column(
                self.content(draft=True, reviews=[("x", "2026-12-01T00:00:00Z")])
            ),
            "drafts",
        )
        self.assertEqual(sync.first_column(self.content(author="r-ryantm")), "bot")
        self.assertEqual(
            sync.first_column(self.content(reviews=[("x", "2026-12-01T00:00:00Z")])),
            "reviewed",
        )
        self.assertEqual(
            sync.first_column(self.content(labels=["12.approvals: 1"])), "approvals"
        )
        self.assertEqual(
            sync.first_column(
                self.content(
                    labels=["12.approvals: 2", "12.approved-by: package-maintainer"]
                )
            ),
            "maintainer",
        )

    def test_the_authors_own_reviews_dont_count(self):
        found = self.content(author="me", reviews=[("me", "2026-12-01T00:00:00Z")])
        self.assertEqual(sync.first_column(found), "backlog")


class Run(unittest.TestCase):
    def test_adds_prs_and_issues_to_their_columns(self):
        github = FakeGitHub(
            prs=[digest_pr(1, "wesnoth: a"), digest_pr(2, "wesnoth: b")],
            issues=[{"n": 3, "title": "Build failure: wesnoth"}],
            nodes={
                1: on_boards(pr(1, draft=True)),
                2: on_boards(pr(2, labels=["12.approvals: 1"])),
                3: on_boards(issue(3)),
            },
        )
        added, _ = run_it(github)
        self.assertEqual(added, {1: "drafts", 2: "approvals", 3: "issues"})
        self.assertEqual(github.added, ["PR_1", "PR_2", "I_3"])
        self.assertEqual(
            github.statuses,
            [
                ("NEW_PR_1", COLUMNS[C.drafts]),
                ("NEW_PR_2", COLUMNS[C.approvals]),
                ("NEW_I_3", COLUMNS[C.issues]),
            ],
        )

    def test_not_twice_and_not_after_a_removal(self):
        github = FakeGitHub(
            prs=[digest_pr(n, "wesnoth: x") for n in (1, 2, 3, 4, 5)],
            items=[item(pr(1))],
            nodes={
                2: on_boards(pr(2), on=["BOARD"]),  # archived there
                3: on_boards(pr(3), removed=["BOARD"]),
                4: on_boards(pr(4, state="CLOSED")),
                5: on_boards(pr(5), on=["OTHER"], removed=["OTHER"]),
            },
        )
        self.assertEqual(run_it(github)[0], {5: "backlog"})

    def test_a_dry_run_changes_nothing(self):
        github = FakeGitHub(
            prs=[digest_pr(1, "wesnoth: a")],
            nodes={1: on_boards(pr(1))},
            items=[
                item(
                    pr(
                        2,
                        labels=["12.approvals: 1"],
                        labeled={"12.approvals: 1": "2026-12-05T00:00:00Z"},
                    )
                )
            ],
        )
        added, moved = run_it(github, apply=False)
        self.assertEqual((added, moved), ({1: "backlog"}, {2: "approvals"}))
        self.assertEqual((github.added, github.statuses), ([], []))

    def test_at_most_max_adds(self):
        many = range(1, config.MAX_ADDS + 6)
        github = FakeGitHub(
            prs=[digest_pr(n, "wesnoth: x") for n in many],
            nodes={n: on_boards(pr(n)) for n in many},
        )
        self.assertEqual(len(run_it(github)[0]), config.MAX_ADDS)

    def test_an_old_digest(self):
        github = FakeGitHub(at="2026-12-12T00:00:00Z")
        with self.assertRaises(ValueError):
            run_it(github)

    def test_a_missing_column(self):
        github = FakeGitHub()
        github.items = []
        team = config.Team(
            list="gaming", org="NixOS", project=124, columns=config.Columns(bot="bots")
        )
        with self.assertRaises(LookupError):
            sync.run(github, team, now=NOW, log=lambda *_: None)


class Moving(unittest.TestCase):
    UPDATED = "2026-12-01T00:00:00Z"
    LATER = "2026-12-05T00:00:00Z"
    EARLIER = "2026-11-20T00:00:00Z"

    def moved(self, *items, backfill=False):
        github = FakeGitHub(items=items)
        return run_it(github, backfill=backfill)[1], github.statuses

    def test_forward_on_a_review_or_label(self):
        moved, statuses = self.moved(
            item(pr(1, reviews=[("x", self.LATER)])),
            item(
                pr(
                    2,
                    labels=["12.approvals: 2"],
                    labeled={"12.approvals: 2": self.LATER},
                ),
                C.reviewed,
            ),
            item(
                pr(
                    3,
                    labels=["12.approved-by: package-maintainer"],
                    labeled={"12.approved-by: package-maintainer": self.LATER},
                ),
                C.approvals,
            ),
            item(pr(4, reviews=[("x", self.LATER)]), C.drafts),
            item(pr(5, reviews=[("x", self.LATER)]), None),
        )
        self.assertEqual(
            moved,
            {
                1: "reviewed",
                2: "approvals",
                3: "maintainer",
                4: "reviewed",
                5: "reviewed",
            },
        )
        self.assertIn(("ITEM_3", COLUMNS[C.maintainer]), statuses)

    def test_never_back_or_from_done_issues_or_legacy(self):
        moved, _ = self.moved(
            item(pr(1, reviews=[("x", self.LATER)]), C.approvals),
            item(pr(2, reviews=[("x", self.LATER)]), C.done),
            item(pr(3, reviews=[("x", self.LATER)]), C.issues),
            item(pr(4, reviews=[("x", self.LATER)], state="CLOSED")),
            item(pr(5, reviews=[("x", self.LATER)]), archived=True),
            item(issue(6)),
            item(pr(7, draft=True, reviews=[("x", self.LATER)]), C.drafts),
            item(
                pr(
                    8,
                    labels=["12.approvals: 1"],
                    labeled={"12.approvals: 1": self.LATER},
                ),
                C.legacy,
            ),
        )
        self.assertEqual(moved, {})

    def test_a_hand_moved_item_stays(self):
        # Reviewed before the item was last changed: someone moved it back.
        moved, _ = self.moved(item(pr(1, reviews=[("x", self.EARLIER)])))
        self.assertEqual(moved, {})

    def test_backfill_moves_it_anyway(self):
        moved, _ = self.moved(item(pr(1, reviews=[("x", self.EARLIER)])), backfill=True)
        self.assertEqual(moved, {1: "reviewed"})


OLD = "2025-11-01T00:00:00Z"  # over a year before NOW
RECENT = "2026-06-01T00:00:00Z"


class Legacy(unittest.TestCase):
    def test_old_ones_are_added_to_legacy(self):
        github = FakeGitHub(
            prs=[digest_pr(n, "wesnoth: x") for n in (1, 2, 3, 4)],
            issues=[{"n": 5, "title": "wesnoth: crashes"}],
            nodes={
                1: on_boards(pr(1, created=OLD, draft=True)),
                2: on_boards(pr(2, created=OLD, commented=RECENT)),
                3: on_boards(pr(3, created=OLD, committed=RECENT)),
                4: on_boards(pr(4, created=OLD, reviews=[("x", RECENT)])),
                5: on_boards(issue(5, created=OLD)),
            },
        )
        added, _ = run_it(github)
        self.assertEqual(
            added,
            {1: "legacy", 2: "backlog", 3: "backlog", 4: "reviewed", 5: "legacy"},
        )
        self.assertIn(("NEW_I_5", COLUMNS[C.legacy]), github.statuses)

    def relegated(self, *items):
        github = FakeGitHub(items=items)
        return run_it(github, relegate_old=True)[1]

    def test_relegates_its_own_unchanged_old_cards(self):
        placed = {"created": "2026-12-13T11:30:00Z", "creator": "bot"}
        moved = self.relegated(
            item(
                issue(1, created=OLD),
                C.issues,
                updated="2026-12-13T11:30:01Z",
                **placed,
            ),
            item(
                pr(2, created=OLD, draft=True),
                C.drafts,
                updated="2026-12-13T11:30:01Z",
                **placed,
            ),
            # Recent, someone else's, moved since, done, legacy already, closed.
            item(
                issue(3, created=RECENT),
                C.issues,
                updated="2026-12-13T11:30:01Z",
                **placed,
            ),
            item(
                issue(4, created=OLD),
                C.issues,
                updated="2026-12-13T11:30:01Z",
                created="2026-12-13T11:30:00Z",
            ),
            item(
                issue(5, created=OLD),
                C.issues,
                updated="2026-12-13T12:00:00Z",
                **placed,
            ),
            item(pr(6, created=OLD), C.done, updated="2026-12-13T11:30:01Z", **placed),
            item(
                pr(7, created=OLD), C.legacy, updated="2026-12-13T11:30:01Z", **placed
            ),
            item(
                issue(8, created=OLD, state="CLOSED"),
                C.issues,
                updated="2026-12-13T11:30:01Z",
                **placed,
            ),
            # Added by hand, before team-boards' first run.
            item(
                issue(9, created=OLD),
                C.issues,
                updated="2026-12-01T09:00:01Z",
                created="2026-12-01T09:00:00Z",
                creator="bot",
            ),
        )
        self.assertEqual(moved, {1: "legacy", 2: "legacy"})

    def test_only_when_asked(self):
        github = FakeGitHub(
            items=[
                item(
                    issue(1, created=OLD),
                    C.issues,
                    updated="2026-12-13T11:30:01Z",
                    created="2026-12-13T11:30:00Z",
                    creator="bot",
                )
            ]
        )
        self.assertEqual(run_it(github)[1], {})


class Label(unittest.TestCase):
    def test_labelled_ones_are_added_too(self):
        github = FakeGitHub(
            prs=[digest_pr(1, "wesnoth: x")],
            labelled=[1, 2, 3],
            nodes={
                1: on_boards(pr(1)),
                2: on_boards(pr(2, title="tetrix: init at 2.5")),
                3: on_boards(issue(3, title="proprietary stuff in OpenSpades")),
            },
        )
        added, _ = run_it(github)
        self.assertEqual(added, {1: "backlog", 2: "backlog", 3: "issues"})
