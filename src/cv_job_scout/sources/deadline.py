"""A time limit for everything one source is asked, however many requests that takes.

A client's own timeout limits each wait for the next bytes, so a server that keeps sending a little, or a board with
hundreds of slow pages, never reaches it.

The clock is checked before each request and on each piece of a body. A server that trickles the headers of its answer
is stopped only by the client's own timeout.
"""

import time
from collections.abc import Iterator
from typing import cast

import httpx


def with_deadline(http: httpx.Client, seconds: float) -> httpx.Client:
    """A client that sends through `http` and raises httpx.ReadTimeout once `seconds` have passed from now."""
    return httpx.Client(
        transport=_DeadlineTransport(http, time.monotonic() + seconds),
        headers=http.headers,
        timeout=http.timeout,
    )


class _DeadlineTransport(httpx.BaseTransport):
    def __init__(self, http: httpx.Client, deadline: float) -> None:
        self._http = http
        self._deadline = deadline

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        left = time_left(self._deadline, request)
        request.extensions["timeout"] = {
            phase: left if limit is None else min(limit, left)
            for phase, limit in request.extensions["timeout"].items()
        }
        response = self._http.send(request, stream=True)
        return httpx.Response(
            response.status_code,
            headers=response.headers,
            stream=_DeadlineStream(response, self._deadline),
        )


class _DeadlineStream(httpx.SyncByteStream):
    """The response's body as it came, still compressed: the client on top decodes it."""

    def __init__(self, response: httpx.Response, deadline: float) -> None:
        self._response = response
        self._deadline = deadline

    def __iter__(self) -> Iterator[bytes]:
        for chunk in cast(httpx.SyncByteStream, self._response.stream):
            time_left(self._deadline, self._response.request)
            yield chunk

    def close(self) -> None:
        self._response.close()


def time_left(deadline: float, request: httpx.Request) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise httpx.ReadTimeout("the source took too long", request=request)
    return left
