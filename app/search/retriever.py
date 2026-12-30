"""Finds the evidence for a question: text chunks and images.

* Text, which includes the descriptions and OCR text of images: hybrid search by meaning
  (vectors) and exact words (BM25), merged into one ranking.
* Images: when the question is about something visual, CLIP also compares it with the pictures.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import date

from .base import Filters, Hit

RRF_K = 60
MAX_IMAGES = 3
CLOSE = 0.03
VISUAL = re.compile(
    r"\b(images?|pictures?|photos?|photographs?|screen ?shots?|screens?|diagrams?|charts?|graphs?|"
    r"plots?|flow ?charts?|logos?|icons?|drawings?|figures?|illustrations?|posters?|scans?|"
    r"visible|visual(ly)?|looks? like|shown in|colou?rs?)\b|\.(png|jpe?g|webp|gif|bmp|tiff?|heic)\b",
    re.I,
)

VIDEO = re.compile(r"\b(videos?|recordings?|recorded|clips?|films?|meetings?|said|says?|spoken)\b", re.I)

# A question made only of these words asks about the files themselves, such as "what do these files contain?"
FILES = set("file files document documents doc docs pdf pdfs folder drive upload uploads uploaded".split())
GENERAL = FILES | set(
    "a about all an and any are can contain contained contains content contents could describe describes do does each "
    "every everything explain for give have has i in inside is it its list me my of on our overview please quick say says "
    "short show so summarise summarize summary synced tell that the their them there these they this those to us "
    "we what whats which with you your s".split()
)
MAX_FILES = 15


@dataclass
class Evidence:
    texts: list[Hit] = field(default_factory=list)
    images: list[Hit] = field(default_factory=list)
    overview: bool = False  # the texts are the beginnings of the files
    more: int = 0  # files that did not fit in an overview


class Retriever:
    def __init__(self, embedder, clip, indexes, min_similarity: float, min_image_similarity: float):
        self.embedder, self.clip, self.indexes = embedder, clip, indexes
        self.min_similarity, self.min_image_similarity = min_similarity, min_image_similarity

    def find(self, query: str, filters: Filters, top_k: int) -> Evidence:
        words = set(re.findall(r"[a-z0-9]+", query.lower()))
        if words <= GENERAL and (words & FILES or filters.doc_ids):
            overview = self.overview(filters, top_k)
            if overview.texts and not all(h.data["mime"].startswith("image/") for h in overview.texts):
                return overview
        if filters.file_type == "image" or VISUAL.search(query):
            texts = []
            if filters.file_type != "image":
                texts = self.search(query, replace(filters, file_type="document"), top_k)
            images = self.search_images(query, filters, MAX_IMAGES)
            if images and not VIDEO.search(query):  # a video that shows the same picture would take its place
                texts = [h for h in texts if not h.data["mime"].startswith("video/")]
            return Evidence(texts, images)

        hits = self.search(query, filters, top_k)
        found = [h for h in hits if h.data["mime"].startswith("image/")]
        # An image answers a question that does not ask for one only if it fits as well as the text
        best = max((h.similarity or 0 for h in hits if h not in found), default=0)
        close = [h for h in found if (h.similarity or 0) >= best - CLOSE]
        images = self._whole_images(list(dict.fromkeys(h.data["doc_id"] for h in close)), filters)
        if not hits and filters.doc_ids:  # "What is this?" about one chosen image
            images = self.search_images(query, filters, MAX_IMAGES)
        return Evidence([h for h in hits if h not in found], images[:MAX_IMAGES])

    def everything(self, filters: Filters) -> list[Hit]:
        """All chunks, file by file and in the order of the text."""
        hits = self.indexes.text.by_vector(self.embedder.embed_query("overview"), filters, 10_000)
        return sorted(hits, key=lambda h: (h.data["folder"], h.data["file_name"], h.data["doc_id"], h.data["chunk_no"]))

    def overview(self, filters: Filters, top_k: int) -> Evidence:
        """How each file begins. For one file, its first chunks."""
        hits = self.everything(filters)
        if not filters.include_archived:
            hits = _only_current(hits)
        if len({h.data["doc_id"] for h in hits}) == 1:
            return Evidence(hits[:top_k])
        first = [h for h in hits if h.data["chunk_no"] == 0]
        return Evidence(first[:MAX_FILES], overview=True, more=max(0, len(first) - MAX_FILES))

    def search(self, query: str, filters: Filters, top_k: int) -> list[Hit]:
        """The text index only."""
        size = max(20, top_k * 4)
        index = self.indexes.text
        by_vector = index.by_vector(self.embedder.embed_query(query), filters, size)
        if not by_vector or by_vector[0].similarity < self.min_similarity:
            return []  # nothing in the documents is about this
        by_keywords = index.by_keywords(query, filters, size)
        ranked = _merge(by_vector, by_keywords)
        if not filters.include_archived:
            ranked = _only_current(ranked)
        return _without_copies(ranked)[:top_k]

    def search_images(self, query: str, filters: Filters, limit: int) -> list[Hit]:
        """Both ways to find an image: what is written about it, and how it looks."""
        filters = replace(filters, file_type="image")
        looks = self.indexes.images.by_vector(self.clip.embed_text(query), filters, 20)
        text = self.indexes.text.by_vector(self.embedder.embed_query(query), filters, 40)
        words = self.indexes.text.by_keywords(query, filters, 40)
        close = {h.data["doc_id"] for h in looks if h.similarity >= self.min_image_similarity}
        close |= {h.data["doc_id"] for h in text if h.similarity >= self.min_similarity}

        by_id = {h.data["doc_id"]: h for h in looks}
        for hit in self._whole_images([h.data["doc_id"] for h in text + words], filters):
            by_id.setdefault(hit.data["doc_id"], hit)
        rankings = [
            [by_id[i] for i in dict.fromkeys(h.data["doc_id"] for h in ranking) if i in by_id]
            for ranking in (looks, text, words)
        ]
        ranked = _merge(*rankings)
        if not filters.doc_ids:  # an image that was chosen by hand is always used
            ranked = [h for h in ranked if h.data["doc_id"] in close]
        return _without_copies(ranked)[:limit]

    def _whole_images(self, ids: list[str], filters: Filters) -> list[Hit]:
        """The full record of these images instead of one chunk, in the given order."""
        ids = list(dict.fromkeys(ids))
        if not ids:
            return []
        found = {
            h.data["doc_id"]: h
            for h in self.indexes.images.by_vector(
                self.clip.embed_text("image"), replace(filters, doc_ids=ids), len(ids)
            )
        }
        return [found[i] for i in ids if i in found]


def _merge(*rankings: list[Hit]) -> list[Hit]:
    """Reciprocal rank fusion: a hit that ranks high in several lists wins."""
    hits, scores = {}, {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking):
            hits.setdefault(hit.id, hit)
            scores[hit.id] = scores.get(hit.id, 0) + 1 / (RRF_K + rank + 1)
    return [hits[i] for i in sorted(scores, key=scores.get, reverse=True)]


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
