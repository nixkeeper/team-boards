import io
import json
import unittest
import urllib.error

from team_boards.github import RAW_RETRY_DELAYS, GitHub, Unavailable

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


class ServerErrors(unittest.TestCase):
    """A file on GitHub's raw file server is tried for longer than the rest."""

    RAW = "https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/prs.json"

    def fetched(self, url, failures, code=503):
        """Return what reading url gives after some failures (code None: no
        answer), or the HTTP status when it's given up, and the seconds
        waited before each retry."""
        left = [code] * failures
        waits = []

        def opener(req, timeout):
            if left:
                if (status := left.pop()) is None:
                    raise urllib.error.URLError("connection reset")
                raise urllib.error.HTTPError(url, status, "x", {}, io.BytesIO())
            return io.BytesIO(b"file")

        github = GitHub(opener=opener, sleep=waits.append)
        try:
            return github.get_bytes(url), waits
        except Unavailable as e:
            return e.code, waits

    def test_a_raw_file_outlasts_a_short_outage(self):
        waits = list(RAW_RETRY_DELAYS)
        self.assertEqual(self.fetched(self.RAW, 5), (b"file", waits))
        self.assertGreaterEqual(sum(waits), 200)

    def test_a_raw_file_is_given_up_in_the_end(self):
        waits = list(RAW_RETRY_DELAYS)
        self.assertEqual(self.fetched(self.RAW, 6), (503, waits))

    def test_a_missing_raw_file_is_not_tried_again(self):
        self.assertEqual(self.fetched(self.RAW, 1, code=404), (404, []))

    def test_no_answer_is_tried_again_too(self):
        waits = list(RAW_RETRY_DELAYS)
        self.assertEqual(self.fetched(self.RAW, 5, code=None), (b"file", waits))
        self.assertEqual(self.fetched(self.RAW, 6, code=None), (None, waits))

    def test_the_api_keeps_its_short_retries(self):
        api = "https://api.github.com/x"
        self.assertEqual(self.fetched(api, 2), (b"file", [10, 20]))
        self.assertEqual(self.fetched(api, 3), (503, [10, 20]))
