"""FAISS for the vectors, plus the chunk texts and metadata that belong to them.

Saved on disk after every change: the vectors in a .faiss file, the rows in a .json file that
names it. The .json is replaced last, so a crash always leaves a matching pair.
"""

import json
import math
import re
import threading
from collections import Counter
from pathlib import Path

import faiss
import numpy as np

from .base import Filters, Hit


def tokens(text: str) -> list[str]:
    return [t.rstrip("s") or t for t in re.findall(r"[a-z0-9]+", text.lower())]


class FaissIndex:
    def __init__(self, data_dir: str, name: str = "text"):
        self.name = "faiss-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        self.folder = Path(data_dir)
        self.file = self.folder / f"{self.name}.json"
        self._lock = threading.RLock()
        self.rows: dict[int, dict] = {}  # the FAISS id of a vector -> its chunk
        self.vectors = None
        self._version = 0
        if self.file.exists():
            saved = json.loads(self.file.read_text())
            self._version = saved["version"]
            self.rows = {int(k): r for k, r in saved["rows"].items()}
            self.vectors = faiss.read_index(str(self._vector_file()))

    def _vector_file(self):
        return self.folder / f"{self.name}.{self._version}.faiss"

    def _save(self):
        old = self._vector_file()
        self._version += 1
        self.folder.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.vectors, str(self._vector_file()))
        new = self.file.with_suffix(".new")
        new.write_text(json.dumps({"version": self._version, "rows": self.rows}))
        new.replace(self.file)
        old.unlink(missing_ok=True)

    def ensure(self, dimension):
        with self._lock:
            if self.vectors is not None:
                return False
            # Exact search; the inner product of unit vectors is their cosine similarity
            self.vectors = faiss.IndexIDMap2(faiss.IndexFlatIP(dimension))
            self._save()
            return True

    def clear(self):
        with self._lock:
            self.rows = {}
            self.vectors.reset()
            self._save()

    def replace(self, doc_id, rows):
        with self._lock:
            self._drop(doc_id)
            first = max(self.rows, default=-1) + 1
            ids = np.arange(first, first + len(rows), dtype="int64")
            self.vectors.add_with_ids(np.array([r["embedding"] for r in rows], "float32"), ids)
            for i, row in zip(ids, rows):
                self.rows[int(i)] = {k: v for k, v in row.items() if k != "embedding"}
            self._save()

    def update(self, doc_id, fields):
        with self._lock:
            for row in self.rows.values():
                if row["doc_id"] == doc_id:
                    row.update(fields)
            self._save()

    def delete(self, doc_id):
        with self._lock:
            if self._drop(doc_id):
                self._save()

    def _drop(self, doc_id) -> bool:
        ids = [i for i, r in self.rows.items() if r["doc_id"] == doc_id]
        if ids:
            self.vectors.remove_ids(np.array(ids, dtype="int64"))
            for i in ids:
                del self.rows[i]
        return bool(ids)

    def _allowed(self, f: Filters) -> dict[int, dict]:
        return {
            i: r
            for i, r in self.rows.items()
            if (f.allow_restricted or not r["restricted"])
            and (f.include_archived or not r["archived"])
            and (not f.folder or f.folder.strip("/").lower() in r["folders"])
            and (not f.file_names or r["file_name"] in f.file_names)
            and (not f.doc_ids or r["doc_id"] in f.doc_ids)
            and (not f.file_type or (f.file_type == "image") == r["mime"].startswith("image/"))
        }

    def beginnings(self) -> dict[str, str]:
        with self._lock:
            return {r["doc_id"]: r["chunk_text"] for r in self.rows.values() if r["chunk_no"] == 0}

    def _hit(self, i, similarity=None):
        row = self.rows[i]
        return Hit(f"{row['doc_id']}:{row['chunk_no']}", dict(row), similarity)

    def by_vector(self, vector, filters, size):
        with self._lock:
            allowed = np.array(list(self._allowed(filters)), dtype="int64")
            if not len(allowed):
                return []
            # The filter works inside the search, so hidden chunks never take up a place
            only = faiss.SearchParameters(sel=faiss.IDSelectorBatch(allowed))
            scores, ids = self.vectors.search(
                np.asarray(vector, "float32")[None], min(size, len(allowed)), params=only
            )
            return [self._hit(int(i), float(s)) for i, s in zip(ids[0], scores[0]) if i >= 0]

    def by_keywords(self, text, filters, size):
        """BM25, the ranking that OpenSearch uses."""
        with self._lock:
            rows = self._allowed(filters)
            if not rows:
                return []
            counts = {i: Counter(tokens(r["chunk_text"])) for i, r in rows.items()}
            average = sum(c.total() for c in counts.values()) / len(counts)
            scores = Counter()
            for word in set(tokens(text)):
                having = [i for i, c in counts.items() if word in c]
                weight = math.log(1 + (len(rows) - len(having) + 0.5) / (len(having) + 0.5))
                for i in having:
                    n, length = counts[i][word], counts[i].total() / average
                    scores[i] += weight * n * 2.2 / (n + 1.2 * (0.25 + 0.75 * length))
            return [self._hit(i) for i, _ in scores.most_common(size)]
