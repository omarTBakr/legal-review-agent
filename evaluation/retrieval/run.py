"""Does the search find the clause? Measured on CUAD, without a language model.

    uv run python -m evaluation.retrieval.run --split tuning     # 50 contracts, to choose settings
    uv run python -m evaluation.retrieval.run --split held-out   # the other 460
    uv run python -m evaluation.retrieval.run --split all

For every category annotated in a contract, CUAD's own question is searched
within that contract. A marked passage counts as found when at least half of its
characters lie in the text the search returned.

The methods return pieces of different sizes, a page against a clause, so
"the top 5" would compare different amounts of reading. They are given the same
number of characters instead, which is also what a prompt has to spend.

Settings are chosen on the tuning contracts only; the held-out ones are for
reporting. Embeddings are cached in evaluation/data/, so a second run is quick.
"""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from business.search.chunking import chunk_page, split_spans
from business.search.fusion import reciprocal_rank_fusion
from business.search.pages import score_page, terms
from business.search.search import PER_RANKING, RERANK_K
from business.search.words import rank_by_words
from data.clients.embedder import OllamaEmbedder
from data.clients.reranker import Reranker
from evaluation.config import DATA_DIR, RESULTS_DIR, get_eval_settings
from evaluation.cuad.download import ensure_dataset
from evaluation.cuad.loader import Contract, load_contracts, load_risk_categories
from evaluation.cuad.sampling import tuning_titles
from shared.config import get_setting

BUDGETS = (3000, 6000, 12000)


def embeddings_for(contract: Contract, embedder: OllamaEmbedder, texts: list[str]) -> np.ndarray:
    """A contract's vectors, from the cache when these exact texts were embedded before."""
    key = hashlib.sha256("\0".join([embedder.model, str(embedder.dimensions), *texts]).encode()).hexdigest()[:24]
    path = DATA_DIR / "embeddings" / f"{key}.npy"

    if path.is_file():
        return np.load(path)

    path.parent.mkdir(parents=True, exist_ok=True)
    vectors = np.asarray(embedder.embed_passages(texts), dtype=np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    np.save(path, vectors)

    return vectors


def rerank_scores(contract: Contract, reranker: Reranker, question: str, candidates: list[int], texts: list[str]) -> list[float]:
    """The cross-encoder's score of each candidate, from the cache when it was asked before."""
    asked = [texts[item] for item in candidates]
    key = hashlib.sha256("\0".join([question, *asked]).encode()).hexdigest()[:24]
    path = DATA_DIR / "reranks" / f"{key}.npy"

    if path.is_file():
        return np.load(path).tolist()

    path.parent.mkdir(parents=True, exist_ok=True)
    scores = reranker.score(question, asked)
    np.save(path, np.asarray(scores, dtype=np.float32))

    return scores


def within(ranking: list[int], spans: list[tuple[int, int]], budget: int) -> list[tuple[int, int]]:
    """The best-ranked spans that fit in `budget` characters; the first always does."""
    chosen, used = [], 0

    for item in ranking:
        start, end = spans[item]
        if chosen and used + end - start > budget:
            break
        chosen.append((start, end))
        used += end - start

    return chosen


def covered(passage: tuple[int, int], chosen: list[tuple[int, int]]) -> bool:
    start, end = passage
    inside = sum(max(0, min(end, right) - max(start, left)) for left, right in chosen)

    return inside * 2 >= end - start


def page_spans(text: str, size: int) -> list[tuple[int, int]]:
    """The pages the earlier search ranked: neighbouring pieces up to a page's length."""
    pages: list[tuple[int, int]] = []

    for start, end, _ in split_spans(text):
        if pages and end - pages[-1][0] <= size:
            pages[-1] = (pages[-1][0], end)
        else:
            pages.append((start, end))

    return pages


def search_contract(
    contract: Contract,
    embedder: OllamaEmbedder,
    questions: dict[str, np.ndarray],
    page_size: int,
    reranker: Reranker | None = None,
) -> list[dict]:
    """Every annotated category of one contract, searched with each method."""
    chunks, _ = chunk_page(contract.text, 1)
    spans = [(chunk.start, chunk.end) for chunk in chunks]
    texts = [chunk.for_embedding for chunk in chunks]
    vectors = embeddings_for(contract, embedder, texts)

    pages = page_spans(contract.text, page_size)
    page_terms = [terms(contract.text[start:end]) for start, end in pages]

    records = []
    for clause in contract.annotated_clauses():
        question = question_for(clause)
        wanted = set(terms(question))
        old = sorted(range(len(pages)), key=lambda item: (-score_page(page_terms[item], wanted), item))
        meaning = [int(item) for item in np.argsort(-(vectors @ questions[question]), kind="stable")]
        words = rank_by_words(texts, question)

        rankings = {
            "old: words, by page": (old, pages),
            "words": (words, spans),
            "meaning": (meaning, spans),
            "meaning + words": (reciprocal_rank_fusion([meaning, words]), spans),
            "meaning x2 + words": (reciprocal_rank_fusion([meaning, words], weights=[2.0, 1.0]), spans),
        }

        if reranker is not None:
            hybrid = rankings["meaning x2 + words"][0]
            pool = sorted(set(meaning[:PER_RANKING]) | set(words[:PER_RANKING]), key=hybrid.index)
            scores = rerank_scores(contract, reranker, question, pool, texts)
            best = [pool[place] for place in sorted(range(len(pool)), key=lambda place: (-scores[place], place))]
            rankings["reranked"] = (best, spans)
            # what the product does when the reranker is on
            rankings["meaning + reranker"] = (reciprocal_rank_fusion([best, meaning], k=RERANK_K), spans)

        for passage in zip(clause.starts, clause.spans, strict=True):
            place = (passage[0], passage[0] + len(passage[1]))
            records.append(
                {
                    "document": contract.title,
                    "category": clause.category,
                    "found": {
                        method: [covered(place, within(ranking, where, budget)) for budget in BUDGETS]
                        for method, (ranking, where) in rankings.items()
                    },
                }
            )

    return records


def question_for(clause) -> str:
    return f"{clause.category}: {clause.definition}"


def summarize(records: list[dict]) -> dict:
    methods = list(records[0]["found"]) if records else []

    return {
        method: {
            str(budget): round(sum(record["found"][method][index] for record in records) / len(records), 4)
            for index, budget in enumerate(BUDGETS)
        }
        for method in methods
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("tuning", "held-out", "all"), default="tuning")
    parser.add_argument("--model", default="", help="embedding model, instead of EMBEDDING_MODEL")
    parser.add_argument("--dimensions", type=int, default=None)
    parser.add_argument("--rerank", action="store_true", help="also order the best clauses with the reranker")
    arguments = parser.parse_args()
    reranker = Reranker() if arguments.rerank else None

    settings = get_setting()
    updates = {"embedding_model": arguments.model} if arguments.model else {}
    if arguments.dimensions is not None:
        updates["embedding_dimensions"] = arguments.dimensions
    embedder = OllamaEmbedder(settings.model_copy(update=updates))

    contracts = load_contracts(ensure_dataset())
    categories = load_risk_categories()
    tuning = tuning_titles(contracts, categories)
    if arguments.split != "all":
        contracts = [contract for contract in contracts if (contract.title in tuning) == (arguments.split == "tuning")]

    questions: dict[str, np.ndarray] = {}
    for contract in contracts:
        for clause in contract.annotated_clauses():
            question = question_for(clause)
            if question not in questions:
                vector = np.asarray(embedder.embed_question(question), dtype=np.float32)
                questions[question] = vector / np.linalg.norm(vector)

    records = []
    for number, contract in enumerate(contracts, 1):
        records.extend(search_contract(contract, embedder, questions, get_eval_settings().page_characters, reranker))
        if number % 25 == 0:
            print(f"{number}/{len(contracts)} contracts", flush=True)

    risky = [record for record in records if record["category"] in categories.risky]
    report = {
        "suite": "retrieval",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "split": arguments.split,
        "contracts": len(contracts),
        "passages": len(records),
        "embedding_model": embedder.model,
        "dimensions": embedder.dimensions,
        "budgets_in_characters": list(BUDGETS),
        "all_passages": summarize(records),
        "risky_passages": {"passages": len(risky), **summarize(risky)},
        "by_category": {
            name: {"passages": len(group), **summarize(group)}
            for name in sorted({record["category"] for record in records})
            if (group := [record for record in records if record["category"] == name])
        },
    }

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = Path(RESULTS_DIR) / f"retrieval-{arguments.split}-{stamp}" / "scorecard.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\n{embedder.model} ({embedder.dimensions or 'full'}): {len(contracts)} contracts, {len(records)} marked passages")
    print(f"{'passages found within':<24}" + "".join(f"{budget:>9,}" for budget in BUDGETS) + "  characters")
    for method, scores in report["all_passages"].items():
        print(f"{method:<24}" + "".join(f"{value:>9.1%}" for value in scores.values()))
    print(f"saved to {path}")


if __name__ == "__main__":
    main()
