import os
import tempfile
import unittest

from team_boards import add_inits, candidates, config
from tests.fakes import FakeGitHub, pr
from tests.fakes import item as board_item

TEAM = config.TEAMS["gaming"]
ISSUE = f"{config.HOME}#5"


def found(*names):
    return {
        n: {"d": f"{n} game", "h": "https://example.org", "why": "x"} for n in names
    }


def issue_with(*lines, accepted=(), dismissed=()):
    body = candidates.render(TEAM, {}, set(accepted), set(dismissed))
    body = body.replace("Nothing to review.", "\n".join(lines))
    return {"number": 5, "body": body}


def review(github, suggest, listed=(), rejected=(), apply=True):
    lines = []
    ticked = candidates.review(
        github,
        TEAM,
        set(listed),
        skip=TEAM.ignored,
        rejected=set(rejected),
        apply=apply,
        log=lines.append,
        find_them=lambda: suggest,
    )
    return ticked, lines


def body(github):
    return github.here[0]["body"]


class Render(unittest.TestCase):
    def test_two_boxes_the_second_below(self):
        text = candidates.render(TEAM, found("newgame"), set(), set())
        self.assertIn(
            "- [ ] `newgame`: newgame game ([homepage](https://example.org))  \n"
            "  _x_\n"
            "  - [ ] not for the list\n",
            text,
        )

    def test_reads_back_what_it_wrote(self):
        text = candidates.render(TEAM, found("a", "b"), {"c"}, {"d"})
        self.assertEqual(
            candidates.parse(text), ({"c"}, {"d"}, set(), set(), {"a", "b"})
        )

    def test_reads_ticks(self):
        text = candidates.render(TEAM, found("a", "b", "c"), set(), set())
        text = text.replace("- [ ] `a`", "- [x] `a`")
        lines = text.splitlines()
        b = next(i for i, line in enumerate(lines) if "`b`" in line)
        lines[b + 2] = lines[b + 2].replace("[ ]", "[x]")
        _, _, add, dismiss, _ = candidates.parse("\n".join(lines))
        self.assertEqual((add, dismiss), ({"a"}, {"b"}))


class Review(unittest.TestCase):
    def test_opens_the_issue(self):
        github = FakeGitHub()
        ticked, _ = review(github, found("newgame", "abuse", "ugs"), listed=["abuse"])
        self.assertEqual(ticked, {})
        self.assertIn("`newgame`", body(github))
        self.assertNotIn("`abuse`", body(github))  # listed
        self.assertNotIn("`ugs`", body(github))  # ignored

    def test_no_issue_for_nothing(self):
        github = FakeGitHub()
        review(github, {})
        self.assertEqual(github.here, [])

    def test_ticked_ones_are_proposed_and_leave_the_checklist(self):
        github = FakeGitHub(
            here=[
                issue_with(
                    "- [x] `newgame`: x  ",
                    "  - [ ] not for the list",
                    "- [ ] `other`: x  ",
                    "  - [x] not for the list",
                    "- [ ] `waiting`: x  ",
                    "  - [ ] not for the list",
                )
            ]
        )
        ticked, _ = review(github, found("newgame", "other", "waiting"))
        self.assertEqual(ticked, {"newgame": ISSUE})
        self.assertEqual(
            candidates.parse(body(github)),
            ({"newgame"}, {"other"}, set(), set(), {"waiting"}),
        )

    def test_still_proposed_until_on_the_list(self):
        github = FakeGitHub(here=[issue_with(accepted=["newgame", "merged"])])
        ticked, _ = review(github, {}, listed=["merged"])
        self.assertEqual(ticked, {"newgame": ISSUE})
        self.assertEqual(candidates.parse(body(github))[0], {"newgame"})

    def test_a_closed_proposal_leaves_it_out(self):
        github = FakeGitHub(here=[issue_with(accepted=["newgame"])])
        ticked, _ = review(github, found("newgame"), rejected=["newgame"])
        self.assertEqual(ticked, {})
        self.assertEqual(candidates.parse(body(github))[:2], (set(), {"newgame"}))

    def test_both_ticked_is_left_alone(self):
        github = FakeGitHub(
            here=[issue_with("- [x] `newgame`: x  ", "  - [x] not for the list")]
        )
        ticked, lines = review(github, found("newgame"))
        self.assertEqual(ticked, {})
        self.assertIn("`newgame`", body(github))
        self.assertTrue(any("both boxes" in line for line in lines))

    def test_not_over_a_change_made_meanwhile(self):
        github = FakeGitHub(here=[issue_with()])
        original = github.rest
        changed = {"body": "someone ticked something", "number": 5}

        def rest(method, path, body=None):
            if method == "GET" and path.endswith("/issues/5"):
                return changed
            return original(method, path, body)

        github.rest = rest
        _, lines = review(github, found("newgame"))
        self.assertFalse([c for c in github.calls if c[0] == "PATCH"])
        self.assertTrue(any("changed while this ran" in line for line in lines))

    def test_a_dry_run_writes_nothing(self):
        github = FakeGitHub()
        review(github, found("newgame"), apply=False)
        self.assertEqual(github.here, [])


class Proposal(unittest.TestCase):
    def test_ticked_ones_go_in_the_pr(self):
        github = FakeGitHub(
            items=[
                board_item(
                    pr(9, "newgame: init at 1", merged=True, state="MERGED"), "✅ Done"
                )
            ],
            here=[issue_with(accepted=["solitaire"])],
        )
        result = add_inits.run(
            github,
            TEAM,
            apply=True,
            exists=set,
            categorized=set,
            suggest=dict,
            log=lambda *_: None,
        )
        self.assertEqual(result, {"newgame": 9, "solitaire": ISSUE})
        opened = next(
            c for c in github.calls if c[0] == "POST" and c[1].endswith("/pulls")
        )
        self.assertIn(f"- `solitaire`: ticked in {ISSUE}", opened[2]["body"])


class Signals(unittest.TestCase):
    def test_nixsoftware_category(self):
        api = config.NIXSOFTWARE
        first = f"{api}/packages?channel=unstable&category_id=2&per_page=100&page=1"
        second = f"{api}/packages?channel=unstable&category_id=2&per_page=100&page=2"
        github = FakeGitHub()
        github.files.update(
            {
                f"{api}/filters/categories": {
                    "data": [{"id": 1, "name": "media"}, {"id": 2, "name": "games"}]
                },
                # A full page, its "next" link without the filters, as the API's.
                first: {
                    "data": [{"attr_path": f"game{i}"} for i in range(99)]
                    + [{"attr_path": "kdePackages.kpat"}],
                    "links": {"next": f"{api}/packages?page=2"},
                },
                second: {"data": [{"attr_path": "vbam"}], "links": {"next": None}},
            }
        )
        found = candidates.catalogued(github, "games")
        self.assertEqual(len(found), 101)
        self.assertLessEqual({"kdePackages.kpat", "vbam"}, found)

    def test_descriptions(self):
        with tempfile.TemporaryDirectory() as root:
            for name, description in {
                "solitaire": "Card game",
                "alacritty": "Terminal emulator",
                "fake-gcs": "Cloud storage emulator",
                "editor": "Text editor",
            }.items():
                d = os.path.join(root, "pkgs", "by-name", name[:2], name)
                os.makedirs(d)
                with open(os.path.join(d, "package.nix"), "w") as f:
                    f.write(f'{{ meta.description = "{description}"; }}')
            self.assertEqual(
                candidates.described(root, TEAM.words), {"solitaire": "game"}
            )

    def test_labelled_merged_prs(self):
        github = FakeGitHub(
            merged=[(2, "newgame: init at 1"), (1, "newgame, other: fix build")]
        )
        self.assertEqual(
            candidates.labelled(github, TEAM.label),
            {"newgame": [2, 1], "other": [1]},
        )
