"""Text -> vectors with a local Ollama model, in batches and with a cache."""

import hashlib

import httpx
import numpy as np

BATCH = 32


class ModelError(Exception):
    pass


class OllamaEmbedder:
    def __init__(self, url: str, model: str, cache):
        self.url, self.model, self.cache = url, model, cache
        # nomic-embed-text was trained with these prefixes
        nomic = model.startswith("nomic-embed-text")
        self.doc_prefix = "search_document: " if nomic else ""
        self.query_prefix = "search_query: " if nomic else ""
        self._dimension = 0

    def dimension(self) -> int:
        if not self._dimension:
            self._dimension = len(self._request(["size"])[0])
        return self._dimension

    def embed_documents(self, texts: list[str]) -> list[np.ndarray]:
        """Text that was embedded before (a copy, a rename, a small edit) costs nothing."""
        keys = [hashlib.sha256(f"{self.model}\n{t}".encode()).hexdigest() for t in texts]
        vectors = self.cache.get_vectors(list(set(keys)))
        missing = {k: t for k, t in zip(keys, texts) if k not in vectors}
        items = list(missing.items())
        for i in range(0, len(items), BATCH):
            part = items[i : i + BATCH]
            new = self._request([self.doc_prefix + text for _, text in part])
            fresh = {key: vector for (key, _), vector in zip(part, new)}
            self.cache.save_vectors(fresh)
            vectors.update(fresh)
        return [vectors[k] for k in keys]

    def embed_query(self, text: str) -> np.ndarray:
        return self._request([self.query_prefix + text])[0]

    def _request(self, texts: list[str]) -> np.ndarray:
        try:
            r = httpx.post(
                f"{self.url}/api/embed", json={"model": self.model, "input": texts}, timeout=120
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ModelError(f"Embedding model {self.model} is unavailable. Is Ollama running?") from e
        vectors = np.array(r.json()["embeddings"], dtype="float32")
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
