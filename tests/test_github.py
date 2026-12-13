import io
import json
import unittest

from team_boards.github import GitHub, Unavailable

WRONG = {
    "errors": [{"message": "Something went wrong while executing your query on now."}]
}


class Answers:
    """An opener answering with each of some JSON bodies in turn."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, req, timeout):
        self.calls += 1
        return io.BytesIO(json.dumps(self.answers.pop(0)).encode())


class GraphQL(unittest.TestCase):
    def test_githubs_own_failure_is_tried_again(self):
        opener = Answers(WRONG, {"data": {"ok": 1}})
        github = GitHub("t", opener=opener, sleep=lambda _: None)
        self.assertEqual(github.graphql("query"), {"ok": 1})
        self.assertEqual(opener.calls, 2)

    def test_gives_up_after_the_tries(self):
        opener = Answers(WRONG, WRONG, WRONG)
        github = GitHub("t", opener=opener, sleep=lambda _: None)
        with self.assertRaises(Unavailable):
            github.graphql("query")
        self.assertEqual(opener.calls, 3)

    def test_other_errors_are_not_tried_again(self):
        opener = Answers({"errors": [{"message": "Could not resolve to a node"}]})
        github = GitHub("t", opener=opener, sleep=lambda _: None)
        with self.assertRaises(Unavailable):
            github.graphql("query")
        self.assertEqual(opener.calls, 1)
