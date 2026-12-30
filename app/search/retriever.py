"""Hybrid search: meaning (vectors) and exact words (BM25), merged into one ranking."""

from datetime import date

from .base import Filters, Hit

RRF_K = 60


class Retriever:
    def __init__(self, embedder, index, min_similarity: float):
        self.embedder, self.index = embedder, index
        self.min_similarity = min_similarity

    def search(self, query: str, filters: Filters, top_k: int) -> list[Hit]:
        size = max(20, top_k * 4)
        by_vector = self.index.by_vector(self.embedder.embed_query(query), filters, size)
        if not by_vector or by_vector[0].similarity < self.min_similarity:
            return []  # nothing in the documents is about this
        by_keywords = self.index.by_keywords(query, filters, size)

        # Reciprocal rank fusion: a chunk that ranks high in both lists wins
        hits, scores = {}, {}
        for ranking in (by_vector, by_keywords):
            for rank, hit in enumerate(ranking):
                hits.setdefault(hit.id, hit)
                scores[hit.id] = scores.get(hit.id, 0) + 1 / (RRF_K + rank + 1)
        ranked = [hits[i] for i in sorted(scores, key=scores.get, reverse=True)]
        if not filters.include_archived:
            ranked = _only_current(ranked)
        return _without_copies(ranked)[:top_k]


def _only_current(hits: list[Hit]) -> list[Hit]:
    """If two files are versions of the same policy, keep the one that applies today."""
    today = date.today().isoformat()

    def rank(data):
        starts = data["effective_date"]
        numbers = tuple(int(n) for n in data["version"].split(".") if n)
        return (starts <= today, starts, numbers)

    best = {}
    for hit in hits:
        code = hit.data["doc_code"]
        if code and (code not in best or rank(hit.data) > rank(best[code])):
            best[code] = hit.data
    keep = {code: rank(data) for code, data in best.items()}
    return [h for h in hits if not h.data["doc_code"] or rank(h.data) == keep[h.data["doc_code"]]]


def _without_copies(hits: list[Hit]) -> list[Hit]:
    seen, out = set(), []
    for hit in hits:
        text = hit.data["chunk_text"].lower()
        if text not in seen:
            seen.add(text)
            out.append(hit)
    return out
