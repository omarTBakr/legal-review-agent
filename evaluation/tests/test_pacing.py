import asyncio

import httpx

from evaluation.common.pacing import ATTEMPTS, PacedTransport


class Clock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def client(statuses, clock, per_minute=60):
    asked = []

    def handler(request):
        asked.append(clock.now)
        return httpx.Response(statuses.pop(0) if statuses else 200)

    transport = PacedTransport(per_minute, httpx.MockTransport(handler), sleep=clock.sleep, clock=lambda: clock.now)
    return httpx.AsyncClient(transport=transport, base_url="http://model"), asked


def test_requests_are_spaced_evenly():
    clock = Clock()
    http, asked = client([], clock, per_minute=30)

    async def run():
        for _ in range(3):
            await http.get("/")

    asyncio.run(run())

    assert asked == [0.0, 2.0, 4.0]


def test_a_refused_request_waits_and_goes_again():
    clock = Clock()
    http, asked = client([429, 429, 200], clock)

    assert asyncio.run(http.get("/")).status_code == 200
    assert len(asked) == 3


def test_it_gives_up_in_the_end():
    clock = Clock()
    http, asked = client([429] * (ATTEMPTS + 5), clock)

    assert asyncio.run(http.get("/")).status_code == 429
    assert len(asked) == ATTEMPTS
