import dataclasses
import gzip
import json
import os
import tempfile
import unittest
from unittest import mock

from team_boards import add_inits, candidates, config
from team_boards.github import Unavailable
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


def review(github, suggest, listed=(), rejected=(), apply=True, missing=()):
    lines = []
    ticked = candidates.review(
        github,
        TEAM,
        set(listed),
        skip=TEAM.ignored,
        rejected=set(rejected),
        apply=apply,
        log=lines.append,
        find_them=lambda: (suggest, list(missing)),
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

    def test_a_missing_source_keeps_what_is_shown(self):
        github = FakeGitHub()
        review(github, found("a", "b", "c", "d", "e"))
        github.here[0]["body"] = body(github).replace("- [ ] `c`", "- [x] `c`")
        before = candidates.entries(body(github))
        ticked, _ = review(
            github, found("a", "new"), listed=["d"], missing=["osgameclones.com"]
        )
        self.assertEqual(set(ticked), {"c"})
        after = candidates.entries(body(github))
        self.assertEqual(sorted(after), ["a", "b", "e", "new"])
        self.assertEqual(after["b"], before["b"])
        self.assertIn(
            "Couldn't be read in the last run: osgameclones.com", body(github)
        )
        # Read again the next day: only what's found, and no notice.
        review(github, found("a"))
        self.assertEqual(sorted(candidates.entries(body(github))), ["a"])
        self.assertNotIn("Couldn't be read", body(github))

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
            suggest=lambda: ({}, []),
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
        packages = {
            "solitaire": {"description": "Card game"},
            "opentyrian2000": {"description": 'Port of the game "Tyrian 2000"'},
            "alacritty": {"description": "Terminal emulator"},
            "fake-gcs": {"description": "Cloud storage emulator"},
            "editor": {"description": "Text editor"},
            "undescribed": {},
        }
        self.assertEqual(
            candidates.described(packages, TEAM.words),
            {"solitaire": "game", "opentyrian2000": "game"},
        )

    def test_channel_index(self):
        index = {
            "packages": {
                "solitaire": {"meta": {"description": "Card game"}},
                "bare": {},
                "emacsPackages.tetris": {"meta": {"description": "Game"}},
            }
        }
        github = FakeGitHub()
        github.files[config.CHANNEL_INDEX] = b"compressed"
        with mock.patch.object(
            candidates, "tool", return_value=json.dumps(index).encode()
        ) as tool:
            self.assertEqual(
                candidates.channel(github, "/nixpkgs"),
                {"solitaire": {"description": "Card game"}, "bare": {}},
            )
        tool.assert_called_once_with("/nixpkgs", "brotli", ["-dc"], b"compressed")

    def test_source_repositories(self):
        github = FakeGitHub()
        packages = {"rotp": {"src": {"gitRepoUrl": "https://x.org/r"}}, "bare": {}}
        github.files[config.SOURCES_URL] = gzip.compress(
            json.dumps({"packages": packages}).encode()
        )
        self.assertEqual(
            candidates.source_repos(github), {"rotp": "https://x.org/r", "bare": None}
        )

    def test_every_signal_is_said(self):
        github = FakeGitHub(merged=[(2, "rotp: init at 1")])
        team = dataclasses.replace(TEAM, catalog=None)
        packages = {"rotp": {"description": "A game", "homepage": "https://rotp.org"}}
        game = {"type": "remake", "originals": ["MoO"], "url": "https://rotp.org"}
        with mock.patch.multiple(
            candidates,
            channel=lambda *_: packages,
            source_repos=lambda _: {},
            games=lambda _: [game],
            info=lambda _rev, names, _exists: {n: {"d": "x", "h": ""} for n in names},
        ):
            found, missing = candidates.find(github, team, "rev", "/nixpkgs", set)
        self.assertEqual(missing, [])
        self.assertEqual(
            found["rotp"]["why"],
            "named in NixOS/nixpkgs#2 (labelled); its description says “game”; "
            "osgameclones.com lists it as a remake of MoO",
        )

    def test_labelled_merged_prs(self):
        github = FakeGitHub(
            merged=[(2, "newgame: init at 1"), (1, "newgame, other: fix build")]
        )
        self.assertEqual(
            candidates.labelled(github, TEAM.label),
            {"newgame": [2, 1], "other": [1]},
        )

    def test_a_source_that_fails_does_not_stop_the_others(self):
        def fails(*_):
            raise Unavailable("down", 503)

        def changed(*_):
            raise KeyError("data")

        def info(_rev, names, _exists):
            return {n: {"d": "x", "h": ""} for n in names}

        sources = {
            "labelled": ("GitHub's labelled PRs", {"pr": [1]}),
            "channel": ("nixos-unstable's index", {"word": {"description": "Game"}}),
            "games": ("osgameclones.com", []),
            "catalogued": ("nixsoftware.org", {"catalog"}),
        }
        every = {"pr", "word", "catalog"}
        gone = {"labelled": "pr", "channel": "word", "catalogued": "catalog"}
        for broken, (said, _) in sources.items():
            for failure in (fails, changed):
                fakes = {n: mock.Mock(return_value=v) for n, (_, v) in sources.items()}
                fakes |= {broken: failure, "info": info, "source_repos": lambda _: {}}
                lines = []
                with (
                    self.subTest(broken=broken, failure=failure.__name__),
                    mock.patch.multiple(candidates, **fakes),
                ):
                    found, missing = candidates.find(
                        None, TEAM, "rev", "/nixpkgs", set, lines.append
                    )
                    self.assertEqual(set(found), every - {gone.get(broken)})
                    self.assertEqual(missing, [said])
                    self.assertTrue(lines[0].startswith(f"::warning::{said}"))


class Clones(unittest.TestCase):
    def cloned(self, packages, *games, sources=None):
        found = candidates.cloned(packages, sources or {}, games)
        return {name: game["name"] for name, game in found.items()}

    def test_by_source_repository(self):
        game = {"name": "Helion", "repo": "https://github.com/Helion-Engine/Helion"}
        self.assertEqual(
            self.cloned(
                {"helion": {}, "other": {}},
                game,
                sources={"helion": "https://github.com/helion-engine/helion.git"},
            ),
            {"helion": "Helion"},
        )

    def test_by_homepage(self):
        game = {
            "name": "ROTP",
            "repo": ["https://github.com/a/rotp", "https://github.com/b/rotp"],
            "url": "https://www.rotp.org/",
        }
        packages = {
            "site": {"homepage": "http://rotp.org"},
            "repo": {"homepage": ["https://x.org", "https://github.com/b/rotp/wiki"]},
            "other": {"homepage": "https://rotp.org/other"},
        }
        self.assertEqual(self.cloned(packages, game), {"site": "ROTP", "repo": "ROTP"})

    def test_not_by_a_homepage_many_games_share(self):
        games = [{"name": n, "url": "https://elpa.gnu.org/"} for n in "ab"]
        self.assertEqual(
            self.cloned({"irony": {"homepage": "https://elpa.gnu.org"}}, *games), {}
        )

    def test_not_by_name_or_a_code_host_alone(self):
        game = {"name": "age", "url": "https://github.com/someone", "repo": None}
        packages = {"age": {"homepage": "https://github.com/someone"}}
        self.assertEqual(self.cloned(packages, game), {})

    def test_what_it_says(self):
        say = candidates.as_clone
        self.assertEqual(
            say({"type": "clone", "originals": ["Doom", "Heretic"]}),
            "a clone of Doom and Heretic",
        )
        self.assertEqual(
            say({"type": "remake", "originals": list("abcde")}),
            "a remake of a, b and 3 others",
        )
        self.assertEqual(say({"type": "new", "originals": ["X"]}), "made after X")
        self.assertEqual(say({"type": "clone"}), "a game")

    def test_names_cannot_write_markdown(self):
        name = "La Abadía\n- [x] `foo` <!-- @someone #1 _a_"
        self.assertEqual(candidates.plain(name), "La Abadía - x foo !-- someone 1 a")

    def test_reads_every_file(self):
        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "games"))
            for f in ("a.yaml", "b.yaml"):
                open(os.path.join(root, "games", f), "w").close()
            fetched = mock.Mock(stdout=root)
            with (
                mock.patch.object(candidates.subprocess, "run", return_value=fetched),
                mock.patch.object(
                    candidates, "tool", return_value=b'[{"name":"a"}]\n[{"name":"b"}]\n'
                ) as tool,
            ):
                self.assertEqual(
                    [g["name"] for g in candidates.games("/nixpkgs")], ["a", "b"]
                )
                self.assertEqual(len(tool.call_args.args[2]), 5)

    def test_no_games_is_an_error(self):
        with (
            tempfile.TemporaryDirectory() as root,
            mock.patch.object(
                candidates.subprocess, "run", return_value=mock.Mock(stdout=root)
            ),
            self.assertRaises(Unavailable),
        ):
            candidates.games("/nixpkgs")
