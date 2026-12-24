"""
The playbook: what we would rather a clause said.

`positions.toml` is meant to be read and edited by people. The positions are
examples written for this project, not legal advice, and no lawyer has checked
them; every answer built on one has to say so.
"""

import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from business.search.words import rank_by_words

POSITIONS_FILE = Path(__file__).parent / "positions.toml"
NOTICE = "An example position written for this project; no lawyer has checked it."


@dataclass(frozen=True)
class Position:
    """One kind of clause: what to ask for, and what to settle for."""

    title: str
    # other words people use for it, so a question finds it
    also: str
    prefer: str
    fallback: str
    refuse: str

    @property
    def for_search(self) -> str:
        # the title and its synonyms count twice: they are what the position is about
        return f"{self.title} {self.also} {self.title} {self.also} {self.prefer} {self.fallback} {self.refuse}"


@lru_cache(maxsize=1)
def positions() -> tuple[Position, ...]:
    with POSITIONS_FILE.open("rb") as handle:
        return tuple(Position(**entry) for entry in tomllib.load(handle)["position"])


def look_up(topic: str, limit: int = 2) -> list[Position]:
    """The positions closest to `topic`, best first; empty when none share a word with it."""
    known = positions()
    return [known[index] for index in rank_by_words([position.for_search for position in known], topic)[:limit]]
