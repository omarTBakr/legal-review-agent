"""
Turning text into vectors.

The model runs behind Ollama, on this machine by default: a contract is
confidential, and searching it should not mean sending it to one more company.

These models were trained with an instruction in front of a question and a
different one, or none, in front of a passage. Leaving it out costs accuracy
without any error, so it is chosen here by model name and never by the caller.
"""

import httpx

from shared.config import Settings, get_setting
from shared.exceptions.retrieval import EmbeddingError

# (question prefix, passage prefix) per model family
_PREFIXES = {
    "embeddinggemma": ("task: search result | query: ", "title: none | text: "),
    "qwen3-embedding": (
        "Instruct: Given a question about a contract, retrieve the clauses that answer it\nQuery: ",
        "",
    ),
    "nomic-embed-text": ("search_query: ", "search_document: "),
}


def prefixes(model: str) -> tuple[str, str]:
    """What this model expects in front of a question and in front of a passage."""
    name = model.rsplit("/", 1)[-1]

    return next((pair for family, pair in _PREFIXES.items() if name.startswith(family)), ("", ""))


class OllamaEmbedder:
    """Embeds questions and passages with one Ollama model."""

    def __init__(self, settings: Settings | None = None, client: httpx.Client | None = None) -> None:
        settings = settings or get_setting()
        self.model = settings.embedding_model
        self.dimensions = settings.embedding_dimensions
        self._batch = settings.embedding_batch_size
        self._question, self._passage = prefixes(self.model)
        self._client = client or httpx.Client(base_url=settings.ollama_base_url, timeout=settings.embedding_timeout_seconds)

    @property
    def index_name(self) -> str:
        """What the vectors are stored under: the same model cut shorter is another index."""
        return f"{self.model}@{self.dimensions}" if self.dimensions else self.model

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch):
            vectors.extend(self._embed([self._passage + text for text in texts[start : start + self._batch]]))

        return vectors

    def embed_question(self, text: str) -> list[float]:
        return self._embed([self._question + text])[0]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        body = {"model": self.model, "input": texts, "truncate": True}
        if self.dimensions:
            body["dimensions"] = self.dimensions

        try:
            response = self._client.post("/api/embed", json=body)
            response.raise_for_status()
            vectors = response.json().get("embeddings") or []
        except (httpx.HTTPError, ValueError) as exc:
            raise EmbeddingError(f"the embedding model {self.model} did not answer: {exc}") from exc

        # a short reply would pair every later text with its neighbour's vector
        if len(vectors) != len(texts):
            raise EmbeddingError(f"asked {self.model} for {len(texts)} vector(s) and got {len(vectors)}")

        return vectors
