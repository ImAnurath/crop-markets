"""One polite request: a passing failure is tried again after a wait, a refusal is not."""

import time
from collections.abc import Callable, Sequence
from typing import Any

import requests


class BrokenReply(ValueError):
    """Raised by a `read` that finds something else than the data it asked for, e.g. a web page."""


# Ended before the whole reply arrived, or something else came; the status can still say 200.
CUT_OFF = (requests.exceptions.ChunkedEncodingError, requests.exceptions.JSONDecodeError, BrokenReply)


def send(request: Callable[[], requests.Response], waits: Sequence[float],
         read: Callable[[requests.Response], Any] = lambda reply: reply) -> Any:
    """The reply to `request`, as `read` returns it. A dropped connection, a timeout, a reply cut
    off halfway, a rate limit (429) or a server error (5xx) is tried again after each of `waits`
    seconds, then raised."""
    for wait in [*waits, None]:
        try:
            reply = request()
            if wait is None or (reply.status_code != 429 and reply.status_code < 500):
                reply.raise_for_status()
                return read(reply)
        except (requests.ConnectionError, requests.Timeout, *CUT_OFF):
            if wait is None:
                raise
        time.sleep(wait)


def send_json(request: Callable[[], requests.Response], waits: Sequence[float]) -> Any:
    """The JSON that `request` returns, with the same retries as `send`."""
    return send(request, waits, read=lambda reply: reply.json())
