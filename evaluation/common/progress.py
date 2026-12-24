"""
Work that survives being stopped.

A full run is thousands of paid calls over hours. Each result is written the
moment it exists, so a crash, a closed laptop or an empty balance costs the
calls in flight and nothing else, and running it again continues from there.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable, Hashable
from pathlib import Path


def read_jsonl(path: Path) -> list[dict]:
    """Every whole record. A last line cut off by a crash is ignored, not fatal."""
    if not path.is_file():
        return []

    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except ValueError:
            continue

    return records


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")


async def run_saved[Item, Result](
    items: list[Item],
    key_of: Callable[[Item], Hashable],
    work: Callable[[Item], Awaitable[Result]],
    path: Path,
    load: Callable[[dict], Result],
    result_key: Callable[[Result], Hashable],
    concurrency: int,
) -> list[Result]:
    """
    Runs `work` on every item not already in `path`, and returns all results in order.

    A result carrying an error is done again on the next run: it is the reason
    somebody restarts one.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {result_key(result): result for result in map(load, read_jsonl(path)) if not result.error}
    # starting from whole lines only, so an appended record cannot join a torn one
    write_jsonl(path, [result.to_dict() for result in done.values()])
    semaphore = asyncio.Semaphore(concurrency)

    async def one(item: Item) -> Result:
        key = key_of(item)
        if key in done:
            return done[key]

        async with semaphore:
            result = await work(item)

        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(result.to_dict()) + "\n")

        return result

    return list(await asyncio.gather(*(one(item) for item in items)))
