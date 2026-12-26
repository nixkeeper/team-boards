import base64
import json
import os
import tempfile
import unittest

from team_boards import add_inits, config
from tests.fakes import LOCK, FakeGitHub, pr
from tests.fakes import item as board_item

TEAM = config.TEAMS["gaming"]
LIST_WITH_SET = (
    '[\n  # keep-sorted start\n  "obs-studio-plugins.wlrobs"\n  # keep-sorted end\n]\n'
)
DONE = TEAM.columns.done


def item(number, title, status, merged=False):
    return board_item(
        pr(number, title, merged=merged, state="MERGED" if merged else "OPEN"), status
    )


NEWER = {
    "rev": "new",
    "lastModified": 1797000000,
    "narHash": "sha256-x",
    "type": "github",
}


def run_it(github, present=None, apply=True, games=(), newer=None, lines=None):
    """Run add-inits; present: what the pinned nixpkgs has (all by default);
    newer: what the newest nixos-unstable has (the same by default)."""
    exists = (
        (lambda names: set(names)) if present is None else (lambda n: n & set(present))
    )
    at = exists if newer is None else (lambda n: n & set(newer))
    return add_inits.run(
        github,
        TEAM,
        apply=apply,
        exists=exists,
        categorized=lambda: set(games),
        suggest=lambda: ({}, []),
        latest=lambda: NEWER,
        exists_at=lambda rev: at,
        log=(lines.append if lines is not None else lambda *_: None),
    )


def pull(number, state, attrs, merged=False):
    return {
        "number": number,
        "state": state,
        "merged_at": "2026-12-01T00:00:00Z" if merged else None,
        "body": f"x\n<!-- team-boards: gaming attrs={','.join(attrs)} -->",
    }


class AddInits(unittest.TestCase):
    def test_merged_inits_in_done(self):
        github = FakeGitHub(
            items=[
                item(1, "newgame: init at 1.0", DONE, merged=True),
                item(2, "other{,-server}: init at 2", DONE, merged=True),
                item(3, "notmerged: init at 1", DONE, merged=False),
                item(4, "backlog: init at 1", "📋 Backlog", merged=True),
                item(5, "abuse: init at 1", DONE, merged=True),  # listed already
                item(6, "wesnoth: 1 -> 2", DONE, merged=True),
            ]
        )
        self.assertEqual(run_it(github), {"newgame": 1, "other": 2, "other-server": 2})

    def test_waits_for_the_channel(self):
        github = FakeGitHub(items=[item(1, "newgame: init at 1.0", DONE, merged=True)])
        self.assertEqual(run_it(github, present=[]), {})
        self.assertFalse([c for c in github.calls if c[0] != "GET"])

    def test_not_what_was_closed_unmerged(self):
        github = FakeGitHub(
            items=[
                item(1, "newgame: init at 1.0", DONE, merged=True),
                item(2, "kept: init at 1.0", DONE, merged=True),
            ],
            pulls=[pull(3, "closed", ["newgame"])],
        )
        self.assertEqual(run_it(github), {"kept": 2})

    def test_opens_the_pr(self):
        github = FakeGitHub(items=[item(9, "newgame: init at 1.0", DONE, merged=True)])
        run_it(github)
        put = next(c for c in github.calls if c[0] == "PUT")
        self.assertEqual(
            put[1], "/repos/bot/nixkeeper/contents/package-lists/gaming.nix"
        )
        text = base64.b64decode(put[2]["content"]).decode()
        self.assertIn('  "joycond"\n  "newgame"\n  "wesnoth"\n', text)
        self.assertEqual(put[2]["branch"], "team-boards/gaming")
        opened = next(
            c for c in github.calls if c[0] == "POST" and c[1].endswith("/pulls")
        )
        self.assertEqual(opened[2]["head"], "bot:team-boards/gaming")
        self.assertEqual(opened[2]["title"], "package-lists: add newgame to gaming")
        self.assertIn("NixOS/nixpkgs#9", opened[2]["body"])
        self.assertIn("attrs=newgame -->", opened[2]["body"])

    def test_an_open_pr_with_the_same_packages_stays(self):
        github = FakeGitHub(
            items=[item(1, "newgame: init at 1.0", DONE, merged=True)],
            pulls=[pull(5, "open", ["newgame"])],
        )
        run_it(github)
        self.assertFalse([c for c in github.calls if c[0] != "GET"])

    def test_an_open_pr_is_updated(self):
        github = FakeGitHub(
            items=[
                item(1, "newgame: init at 1.0", DONE, merged=True),
                item(2, "kept: init at 1.0", DONE, merged=True),
            ],
            pulls=[pull(5, "open", ["newgame"])],
        )
        run_it(github)
        self.assertIn(
            ("PATCH", f"/repos/{config.NIXKEEPER}/pulls/5"),
            [c[:2] for c in github.calls],
        )
        self.assertFalse(
            [c for c in github.calls if c[0] == "POST" and c[1].endswith("/pulls")]
        )

    def test_a_dry_run_changes_nothing(self):
        github = FakeGitHub(items=[item(1, "newgame: init at 1.0", DONE, merged=True)])
        self.assertEqual(run_it(github, apply=False), {"newgame": 1})
        self.assertFalse([c for c in github.calls if c[0] != "GET"])

    def test_without_a_fork_a_branch_of_nixkeeper(self):
        github = FakeGitHub(items=[item(9, "newgame: init at 1.0", DONE, merged=True)])
        github.fork = False
        run_it(github)
        put = next(c for c in github.calls if c[0] == "PUT")
        self.assertEqual(
            put[1], f"/repos/{config.NIXKEEPER}/contents/package-lists/gaming.nix"
        )
        self.assertFalse([c for c in github.calls if "merge-upstream" in c[1]])
        opened = next(
            c for c in github.calls if c[0] == "POST" and c[1].endswith("/pulls")
        )
        self.assertEqual(opened[2]["head"], "nixkeeper:team-boards/gaming")

    def test_a_package_in_one_of_the_lists_sets(self):
        github = FakeGitHub(
            items=[item(1, "obs-aitum-stream-suite: init at 1.2.6", DONE, merged=True)],
            text=LIST_WITH_SET,
        )
        found = run_it(github, present=["obs-studio-plugins.obs-aitum-stream-suite"])
        self.assertEqual(found, {"obs-studio-plugins.obs-aitum-stream-suite": 1})

    def test_not_one_listed_already_in_a_set(self):
        listed = LIST_WITH_SET.replace("wlrobs", "obs-aitum-stream-suite")
        github = FakeGitHub(
            items=[item(1, "obs-aitum-stream-suite: init at 1.2.6", DONE, merged=True)],
            text=listed,
        )
        lines = []
        found = add_inits.run(
            github,
            TEAM,
            exists=lambda _: {"obs-studio-plugins.obs-aitum-stream-suite"},
            categorized=set,
            suggest=lambda: ({}, []),
            log=lines.append,
        )
        self.assertEqual(found, {})
        self.assertNotIn("not in nixkeeper's nixpkgs yet", lines[0])


class Bump(unittest.TestCase):
    LISTED = {"abuse", "joycond", "wesnoth"}  # the fakes' list

    def test_pins_the_newer_nixpkgs_that_has_them(self):
        github = FakeGitHub(items=[item(9, "newgame: init at 1.0", DONE, merged=True)])
        lines = []
        found = run_it(
            github, present=self.LISTED, newer=self.LISTED | {"newgame"}, lines=lines
        )
        self.assertEqual(found, {"newgame": 9})
        puts = [c for c in github.calls if c[0] == "PUT"]
        self.assertEqual(
            [c[2]["message"] for c in puts][1], "flake.lock: update nixpkgs"
        )
        lock = json.loads(base64.b64decode(puts[1][2]["content"]))
        self.assertEqual(lock["nodes"]["nixpkgs"]["locked"], NEWER)
        self.assertEqual(lock["nodes"]["nixpkgs"]["original"]["ref"], "nixos-unstable")
        opened = next(
            c for c in github.calls if c[0] == "POST" and c[1].endswith("/pulls")
        )
        self.assertIn("updates nixpkgs in flake.lock too", opened[2]["body"])
        self.assertIn("2026-", opened[2]["body"])
        self.assertIn("nixos-unstable new", "\n".join(lines))

    def test_not_when_the_newer_lacks_them_too(self):
        github = FakeGitHub(items=[item(9, "newgame: init at 1.0", DONE, merged=True)])
        self.assertEqual(run_it(github, present=self.LISTED, newer=self.LISTED), {})
        self.assertFalse([c for c in github.calls if c[0] != "GET"])

    def test_not_when_the_newer_drops_listed_ones(self):
        github = FakeGitHub(items=[item(9, "newgame: init at 1.0", DONE, merged=True)])
        lines = []
        found = run_it(
            github,
            present=self.LISTED,
            newer={"abuse", "joycond", "newgame"},
            lines=lines,
        )
        self.assertEqual(found, {})
        self.assertIn("not wesnoth (listed)", "\n".join(lines))

    def test_no_bump_when_nothing_waits(self):
        github = FakeGitHub(items=[item(9, "newgame: init at 1.0", DONE, merged=True)])
        run_it(github, newer=set())
        self.assertEqual(
            [c[2]["message"] for c in github.calls if c[0] == "PUT"],
            ["package-lists: add newgame to gaming"],
        )

    def test_rewrites_the_lock_as_nix_does(self):
        self.assertEqual(
            add_inits.bumped(LOCK, {"rev": "old", "lastModified": 1, "type": "github"}),
            LOCK,
        )


class Category(unittest.TestCase):
    def test_packages_in_the_category_are_proposed(self):
        github = FakeGitHub(items=[item(9, "newgame: init at 1.0", DONE, merged=True)])
        found = run_it(github, games=["newgame", "solitaire", "wesnoth"])
        self.assertEqual(found, {"newgame": 9, "solitaire": None})
        opened = next(
            c for c in github.calls if c[0] == "POST" and c[1].endswith("/pulls")
        )
        self.assertIn(
            "- `solitaire`: its desktop entry's category is Game", opened[2]["body"]
        )
        self.assertIn("- `newgame`: NixOS/nixpkgs#9", opened[2]["body"])

    def test_not_what_was_closed_unmerged(self):
        github = FakeGitHub(pulls=[pull(3, "closed", ["solitaire"])])
        self.assertEqual(run_it(github, games=["solitaire"]), {})

    def test_reads_categories(self):
        nix = 'makeDesktopItem { categories = [\n "Game"\n "ArcadeGame" ]; }'
        self.assertTrue(add_inits.has_category(nix, "Game"))
        self.assertFalse(add_inits.has_category(nix.replace('"Game"', ""), "Game"))
        self.assertTrue(add_inits.has_category("Categories=Game;Emulator;", "Game"))
        self.assertFalse(add_inits.has_category("Categories=GameTool;", "Game"))
        self.assertFalse(add_inits.has_category('categories = [ "Utility" ];', "Game"))

    def test_finds_them_in_by_name(self):
        with tempfile.TemporaryDirectory() as root:
            for name, text in {
                "so/solitaire/package.nix": 'categories = [ "Game" ];',
                "so/solitaire/data/x.desktop": "Categories=Game;",
                "ed/editor/package.nix": 'categories = [ "Utility" ];',
                "da/daemon/package.nix": "{ }",
            }.items():
                path = os.path.join(root, "pkgs", "by-name", name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(text)
            open(os.path.join(root, "pkgs", "by-name", "README.md"), "w").close()
            self.assertEqual(add_inits.in_category(root, "Game"), {"solitaire"})


class PinnedTest(unittest.TestCase):
    def test_reads_nixkeepers_nixpkgs(self):
        lock = {
            "nodes": {
                "root": {"inputs": {"nixpkgs": "nixpkgs_2"}},
                "nixpkgs": {"locked": {"rev": "old"}},
                "nixpkgs_2": {"locked": {"rev": "abc123"}},
            }
        }

        class Lock:
            def get_text(self, url):
                assert url == config.LOCK_URL, url
                return json.dumps(lock)

        self.assertEqual(add_inits.pinned(Lock()), "abc123")
