"""Asking GitHub: its GraphQL and REST APIs, and raw files."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
USER_AGENT = "nixkeeper-team-boards (+https://github.com/nixkeeper/team-boards)"
TIMEOUT = 60
# Seconds before each retry of a request GitHub answers with a server error.
RETRY_DELAYS = (10, 20)
# The same for files on GitHub's raw file server (the lists and digests), tried
# for about four minutes: it can answer 503 for a while (2026-12-27).
RAW_HOST = "raw.githubusercontent.com"
RAW_RETRY_DELAYS = (5, 15, 30, 60, 120)
# How GitHub's GraphQL API says it failed on its side, in a 200 answer:
# "Something went wrong while executing your query on <time>. ...".
TRANSIENT = "Something went wrong while executing your query"


class Unavailable(Exception):
    """GitHub couldn't be read, or refused a request.

    Attributes:
        code: The HTTP status, when it answered.
    """

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class GitHub:
    """A client for GitHub, with an optional token."""

    def __init__(self, token=None, opener=urllib.request.urlopen, sleep=time.sleep):
        self.token = token
        self.opener = opener
        self.sleep = sleep

    def _request(self, method, url, body=None, as_bytes=False):
        """Send a request and return its answer, as JSON (None when empty)
        or, with as_bytes, as it came.

        A server error is tried again, after RETRY_DELAYS (RAW_RETRY_DELAYS
        for a file on RAW_HOST).

        Raises:
            Unavailable: It failed.
        """
        headers = {"User-Agent": USER_AGENT}
        if url.startswith(API):
            headers["Accept"] = "application/vnd.github+json"
            headers["X-GitHub-Api-Version"] = "2022-11-28"
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        host = urllib.parse.urlsplit(url).netloc
        delays = RAW_RETRY_DELAYS if host == RAW_HOST else RETRY_DELAYS
        # None: the last try, which returns or raises.
        for delay in (*delays, None):  # pragma: no branch
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with self.opener(req, timeout=TIMEOUT) as resp:
                    raw = resp.read()
                break
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                if e.code >= 500 and delay is not None:
                    self.sleep(delay)
                    continue
                raise Unavailable(f"{host}: {e.code} {detail}", e.code) from e
            except (urllib.error.URLError, OSError) as e:
                if delay is not None:
                    self.sleep(delay)
                    continue
                raise Unavailable(f"{host}: {getattr(e, 'reason', e)}") from e
        if as_bytes:
            return raw
        try:
            return json.loads(raw) if raw else None
        except ValueError as e:
            raise Unavailable(f"{host}: not JSON") from e

    def get(self, url):
        """Return a URL's JSON (a raw file, or a REST path under API)."""
        return self._request("GET", url)

    def get_text(self, url):
        """Return a file's text (a raw file)."""
        return self.get_bytes(url).decode()

    def get_bytes(self, url):
        """Return a file's bytes (a raw file)."""
        return self._request("GET", url, as_bytes=True)

    def rest(self, method, path, body=None):
        """Call the REST API: path is under API ("/repos/...")."""
        return self._request(method, API + path, body)

    def graphql(self, query, variables=None):
        """Run a GraphQL query or mutation and return its data.

        An answer with only GitHub's own failures is tried again, after
        RETRY_DELAYS: the board's mutations (adding an item, setting its Status)
        give the same result when repeated.

        Raises:
            Unavailable: It failed, or GitHub answered with errors.
        """
        body = {"query": query, "variables": variables or {}}
        # None: the last try, which returns or raises.
        for delay in (*RETRY_DELAYS, None):  # pragma: no branch
            answer = self._request("POST", API + "/graphql", body)
            errors = answer.get("errors")
            if not errors:
                return answer["data"]
            messages = "; ".join(e.get("message", "?") for e in errors)
            transient = all(TRANSIENT in e.get("message", "") for e in errors)
            if not transient or delay is None:
                raise Unavailable(f"GraphQL: {messages}")
            self.sleep(delay)
