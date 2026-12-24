"""One polite request: a passing failure is tried again after a wait, a refusal is not."""

import time
from collections.abc import Callable, Sequence

import requests


def send(request: Callable[[], requests.Response], waits: Sequence[float]) -> requests.Response:
    """The reply to `request`. A dropped connection, a timeout, a rate limit (429) or a server
    error (5xx) is tried again after each of `waits` seconds, then raised."""
    for wait in [*waits, None]:
        try:
            reply = request()
        except (requests.ConnectionError, requests.Timeout):
            if wait is None:
                raise
        else:
            if wait is None or (reply.status_code != 429 and reply.status_code < 500):
                reply.raise_for_status()
                return reply
        time.sleep(wait)
