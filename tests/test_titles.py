import unittest

from team_boards import lists, titles


class Titles(unittest.TestCase):
    def test_names(self):
        self.assertEqual(titles.names("wesnoth: 1.18 -> 1.19"), {"wesnoth"})
        self.assertEqual(
            titles.names("[26.05] abuse, joycond: fix"), {"abuse", "joycond"}
        )
        self.assertEqual(
            titles.names("maintainers: add x; osu-lazer, osu-lazer-bin: add x"),
            {"maintainers", "osu-lazer", "osu-lazer-bin"},
        )
        self.assertEqual(titles.names("Fix shellcheck SC2148"), set())
        self.assertEqual(titles.names("nixos/fex: init module"), set())

    def test_a_mass_change_names_nothing(self):
        self.assertEqual(
            titles.names("airstrike, cpuminer and 10 more: enable strictDeps"), set()
        )

    def test_inits(self):
        self.assertEqual(titles.inits("foo: init at 1.0"), ["foo"])
        self.assertEqual(
            titles.inits("opennox{,-hd,-server}: init at 1.9.0-alpha13"),
            ["opennox", "opennox-hd", "opennox-server"],
        )
        self.assertEqual(titles.inits("bar: 1 -> 2; foo: init at 0.1"), ["foo"])
        self.assertEqual(titles.inits("foo: 1.0 -> 1.1"), [])
        self.assertEqual(titles.inits("nixos/fex: init module"), [])


class Lists(unittest.TestCase):
    TEXT = '[\n  # keep-sorted start\n  "b"\n  "d"\n  # keep-sorted end\n]\n'

    def test_attrs(self):
        self.assertEqual(lists.attrs(self.TEXT), {"b", "d"})

    def test_add_keeps_the_order(self):
        self.assertEqual(
            lists.add(self.TEXT, ["c", "a_b", "a-b"]),
            '[\n  # keep-sorted start\n  "a-b"\n  "a_b"\n  "b"\n  "c"\n  "d"\n'
            "  # keep-sorted end\n]\n",
        )

    def test_a_list_without_its_block(self):
        with self.assertRaises(ValueError):
            lists.add('[ "a" ]', ["b"])
