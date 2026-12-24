"""
Ranking clauses by the words they share with a question.

BM25: a word that is rare in this contract counts for more than one on every
page, and a long clause gets no credit for its length alone. Embeddings blur
exact things, a name or a defined term, and those are what this finds. Clause
numbers are `exact.py`'s.
"""

import math
import re
from collections import Counter

from business.search.pages import terms

K1 = 1.2
B = 0.75

_SUFFIX = re.compile(r"(?:ations?|ating|ated|ates?|ments?|ings?|ions?|ed|es|s)$")


def stem(word: str) -> str:
    """Crude on purpose: "terminated" and "termination" only have to meet."""
    short = _SUFFIX.sub("", word)

    return short if len(short) >= 4 else word


def rank_by_words(texts: list[str], question: str) -> list[int]:
    """Indices of the texts sharing words with the question, best first."""
    wanted = {stem(word) for word in terms(question)}
    documents = [Counter(stem(word) for word in terms(text)) for text in texts]
    if not wanted or not documents:
        return []

    lengths = [sum(counts.values()) for counts in documents]
    average = sum(lengths) / len(lengths) or 1.0
    found_in = {word: sum(1 for counts in documents if word in counts) for word in wanted}

    scored = []
    for index, counts in enumerate(documents):
        score = 0.0
        for word in wanted & counts.keys():
            rarity = math.log(1 + (len(documents) - found_in[word] + 0.5) / (found_in[word] + 0.5))
            count = counts[word]
            score += rarity * count * (K1 + 1) / (count + K1 * (1 - B + B * lengths[index] / average))
        if score > 0:
            scored.append((-score, index))

    return [index for _, index in sorted(scored)]
