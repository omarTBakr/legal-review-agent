"""Merging a ranking by meaning with a ranking by words."""

# the usual constant: large enough that first place in one list does not
# automatically beat second place in both
RRF_K = 60


def reciprocal_rank_fusion(rankings: list[list[int]], k: int = RRF_K, weights: list[float] | None = None) -> list[int]:
    """
    One ranking out of several, by position rather than by score.

    A cosine similarity and a text-search rank are not on the same scale, so
    adding them would let one drown the other. Positions are comparable. Ties
    fall back to the id, so the same question gives the same order every time.
    """
    weights = weights or [1.0] * len(rankings)
    scores: dict[int, float] = {}

    for ranking, weight in zip(rankings, weights, strict=True):
        for position, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + weight / (k + position)

    return sorted(scores, key=lambda item: (-scores[item], item))
