"""
The playbook: what we would rather a clause said.

`positions.toml` is meant to be read and edited by people. The positions are
examples written for this project, not legal advice, and no lawyer has checked
them; every answer built on one has to say so.
"""

import re
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from business.search.words import rank_by_words, stem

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


@lru_cache(maxsize=1)
def _names() -> tuple[tuple[tuple[str, ...], Position], ...]:
    """Every name a position goes by, as word stems, the most specific name first."""
    names = [
        (tuple(_stems(name)), position)
        for position in positions()
        for name in (position.title, *position.also.split(","))
        if name.strip()
    ]

    return tuple(sorted(names, key=lambda entry: -len(entry[0])))


def _stems(text: str) -> list[str]:
    return [stem(word) for word in re.findall(r"[a-z]+", text.lower())]


def position_for(category: str, description: str) -> Position | None:
    """
    The position on this kind of risk, or None.

    Stricter than `look_up`: this is shown beside a risk without anyone having
    asked, so a loose match would put the wrong advice there. Every word of one
    of the position's names has to be in the risk's category, or, for a name of
    several words, in its description.
    """
    in_category, in_description = set(_stems(category)), set(_stems(description))

    for name, position in _names():
        if set(name) <= in_category or (len(name) > 1 and set(name) <= in_description):
            return position

    return None
