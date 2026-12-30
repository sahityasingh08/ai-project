"""The same search in plain NumPy, for tests and for running without Docker."""

import json
import math
import re
import threading
from collections import Counter
from pathlib import Path

import numpy as np

from .base import Filters, Hit


def tokens(text: str) -> list[str]:
    return [t.rstrip("s") or t for t in re.findall(r"[a-z0-9]+", text.lower())]


class LocalIndex:
    def __init__(self, data_dir: str, name: str = "local"):
        self.name = name
        self.file = Path(data_dir) / "index.json"
        self._lock = threading.RLock()
        self.rows = json.loads(self.file.read_text()) if self.file.exists() else None

    def _save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        new = self.file.with_suffix(".new")
        new.write_text(json.dumps(self.rows))
        new.replace(self.file)

    def ensure(self, dimension):
        with self._lock:
            if self.rows is not None:
                return False
            self.rows = {}
            self._save()
            return True

    def clear(self):
        with self._lock:
            self.rows = {}
            self._save()

    def replace(self, doc_id, rows):
        with self._lock:
            self._drop(doc_id)
            self.rows.update({f"{doc_id}:{r['chunk_no']}": r for r in rows})
            self._save()

    def update(self, doc_id, fields):
        with self._lock:
            for row in self.rows.values():
                if row["doc_id"] == doc_id:
                    row.update(fields)
            self._save()

    def delete(self, doc_id):
        with self._lock:
            self._drop(doc_id)
            self._save()

    def _drop(self, doc_id):
        self.rows = {k: r for k, r in self.rows.items() if r["doc_id"] != doc_id}

    def _allowed(self, f: Filters):
        with self._lock:
            return [
                (key, dict(r))
                for key, r in (self.rows or {}).items()
                if (f.allow_restricted or not r["restricted"])
                and (f.include_archived or not r["archived"])
                and (not f.folder or f.folder.strip("/").lower() in r["folders"])
                and (not f.file_names or r["file_name"] in f.file_names)
                and (not f.doc_ids or r["doc_id"] in f.doc_ids)
            ]

    def by_vector(self, vector, filters, size):
        found = [
            Hit(key, row, float(np.dot(row.pop("embedding"), vector)))
            for key, row in self._allowed(filters)
        ]
        return sorted(found, key=lambda h: -h.similarity)[:size]

    def by_keywords(self, text, filters, size):
        """BM25, the ranking that OpenSearch uses."""
        rows = self._allowed(filters)
        counts = [Counter(tokens(r["chunk_text"])) for _, r in rows]
        if not rows:
            return []
        average = sum(c.total() for c in counts) / len(counts)
        scores = [0.0] * len(rows)
        for word in set(tokens(text)):
            having = sum(word in c for c in counts)
            weight = math.log(1 + (len(rows) - having + 0.5) / (having + 0.5))
            for i, c in enumerate(counts):
                scores[i] += (
                    weight * c[word] * 2.2 / (c[word] + 1.2 * (0.25 + 0.75 * c.total() / average))
                )
        best = sorted((i for i in range(len(rows)) if scores[i] > 0), key=lambda i: -scores[i])
        for i in best[:size]:
            rows[i][1].pop("embedding")
        return [Hit(*rows[i]) for i in best[:size]]
