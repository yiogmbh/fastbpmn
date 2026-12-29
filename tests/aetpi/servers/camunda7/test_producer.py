import asyncio

import httpx2
import pytest

from fastbpmn.aetpi.servers.camunda7.producer import SimpleExternalTaskProducer


def status_error(status_code: int) -> httpx2.HTTPStatusError:
    return httpx2.HTTPStatusError(
        "failed",
        request=httpx2.Request("POST", "http://localhost/external-task"),
        response=httpx2.Response(status_code),
    )


async def run_producer(outcomes: list) -> list[float]:
    """Poll once per outcome and return the pauses made between the polls"""
    shutdown = asyncio.Event()
    pauses: list[float] = []

    async def fetch(limit: int) -> list:
        outcome = outcomes.pop(0)
        if not outcomes:
            shutdown.set()
        if outcome is None:
            return []
        raise outcome

    producer = SimpleExternalTaskProducer(
        shutdown, fetch, asyncio.Queue(maxsize=1), poll_interval=0.001
    )

    async def pause(seconds: float):
        pauses.append(seconds)

    producer._pause = pause
    await producer()

    assert not outcomes
    return pauses


@pytest.mark.parametrize(
    "error, expected",
    [
        (status_error(401), [5, 10, 20, 40, 80, 160, 300, 300]),
        (status_error(503), [5, 10, 20, 40, 60, 60, 60, 60]),
        (httpx2.ReadTimeout("timeout"), [5, 10, 20, 40, 60, 60, 60, 60]),
    ],
)
async def test_failed_polls_back_off(error: Exception, expected: list):
    assert await run_producer([error] * 8) == expected


async def test_successful_poll_resets_the_delay():
    error = status_error(401)

    assert await run_producer([error, error, None, error]) == [5, 10, 5]


async def test_pause_ends_on_shutdown():
    shutdown = asyncio.Event()
    producer = SimpleExternalTaskProducer(shutdown, None, asyncio.Queue(maxsize=1))
    asyncio.get_running_loop().call_later(0.05, shutdown.set)

    await asyncio.wait_for(producer._pause(300), timeout=2)
