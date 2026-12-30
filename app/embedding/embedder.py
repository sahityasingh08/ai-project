"""What every text embedder shares: batches, unit-length vectors and the cache."""

import hashlib

import numpy as np

BATCH = 32


class ModelError(Exception):
    """A model is missing or not running. Trying again later may work."""


def unit(vectors) -> np.ndarray:
    vectors = np.asarray(vectors, dtype="float32")
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


class Embedder:
    doc_prefix = query_prefix = ""

    def __init__(self, model: str, cache):
        self.model, self.cache = model, cache
        self._dimension = 0

    def _encode(self, texts: list[str]) -> np.ndarray:
        raise NotImplementedError

    def dimension(self) -> int:
        if not self._dimension:
            self._dimension = len(self._encode(["size"])[0])
        return self._dimension

    def embed_documents(self, texts: list[str]) -> list[np.ndarray]:
        """Text that was embedded before (a copy, a rename, a small edit) costs nothing."""
        keys = [hashlib.sha256(f"{self.model}\n{t}".encode()).hexdigest() for t in texts]
        vectors = self.cache.get_vectors(list(set(keys)))
        missing = {k: t for k, t in zip(keys, texts) if k not in vectors}
        items = list(missing.items())
        for i in range(0, len(items), BATCH):
            part = items[i : i + BATCH]
            new = self._encode([self.doc_prefix + text for _, text in part])
            fresh = {key: vector for (key, _), vector in zip(part, new)}
            self.cache.save_vectors(fresh)
            vectors.update(fresh)
        return [vectors[k] for k in keys]

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode([self.query_prefix + text])[0]
