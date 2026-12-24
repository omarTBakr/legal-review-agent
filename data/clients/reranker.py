"""
Reading each found clause next to the question.

An embedding is made of a clause without knowing what will be asked. A
cross-encoder reads the two together, which is slower and better, so it only
sees the best of what the search found.

It runs behind llama.cpp's server, on this machine, for the same reason the
embedding model does: a contract is confidential.
"""

import httpx

from shared.config import Settings, get_setting
from shared.exceptions.retrieval import RerankError

# a question and a clause share 2,048 tokens; the start of a clause says what it is about
MAX_CHARACTERS = 5000


class Reranker:
    """Scores passages against a question with one cross-encoder."""

    def __init__(self, settings: Settings | None = None, client: httpx.Client | None = None) -> None:
        settings = settings or get_setting()
        self._client = client or httpx.Client(base_url=settings.reranker_url, timeout=settings.reranker_timeout_seconds)

    def score(self, question: str, texts: list[str]) -> list[float]:
        """One score per text, in the order given. Higher is a better answer; the scale means nothing else."""
        if not texts:
            return []

        body = {"query": question, "documents": [text[:MAX_CHARACTERS] for text in texts], "top_n": len(texts)}

        try:
            response = self._client.post("/v1/rerank", json=body)
            response.raise_for_status()
            scores = {int(item["index"]): float(item["relevance_score"]) for item in response.json()["results"]}
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise RerankError(f"the reranker did not answer: {exc}") from exc

        # a missing score would silently drop a clause that was found
        if set(scores) != set(range(len(texts))):
            raise RerankError(f"asked the reranker about {len(texts)} clause(s) and got {len(scores)} score(s)")

        return [scores[index] for index in range(len(texts))]
