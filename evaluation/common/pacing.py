"""
Keeping under a free endpoint's rate limit instead of running into it.

`retry.py` repeats a whole step when it is throttled. That is not enough once a
step makes several calls: the review would be paid for again because a
correction after it was refused, and a correction that is skipped when it fails
would be skipped because the server was busy, which measures the server.

So the calls are spaced out here, below everything that counts them, and one
that is refused waits and goes again.
"""

import asyncio
import random
import time

import httpx

ATTEMPTS = 12
MAX_WAIT_SECONDS = 60.0


class PacedTransport(httpx.AsyncBaseTransport):
    """At most `per_minute` requests a minute, evenly spaced; a 429 is waited out."""

    def __init__(self, per_minute: int, inner: httpx.AsyncBaseTransport | None = None, sleep=asyncio.sleep, clock=time.monotonic):
        self._gap = 60.0 / per_minute
        self._inner = inner or httpx.AsyncHTTPTransport()
        self._sleep, self._clock = sleep, clock
        self._next = 0.0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        for attempt in range(1, ATTEMPTS + 1):
            await self._turn()
            response = await self._inner.handle_async_request(request)
            if response.status_code != 429 or attempt == ATTEMPTS:
                return response

            await response.aclose()
            wait = min(2.0**attempt, MAX_WAIT_SECONDS)
            await self._sleep(wait + random.uniform(0, wait / 4))

        raise AssertionError("unreachable")

    async def _turn(self) -> None:
        # the place in the queue is taken before waiting, so no two callers share one
        now = self._clock()
        mine = max(now, self._next)
        self._next = mine + self._gap
        if mine > now:
            await self._sleep(mine - now)

    async def aclose(self) -> None:
        await self._inner.aclose()
