"""Text -> vectors with a local Ollama model."""

import httpx

from .embedder import Embedder, ModelError, unit


class OllamaEmbedder(Embedder):
    def __init__(self, url: str, model: str, cache):
        super().__init__(model, cache)
        self.url = url
        if model.startswith("nomic-embed-text"):  # trained with these prefixes
            self.doc_prefix, self.query_prefix = "search_document: ", "search_query: "

    def _encode(self, texts):
        try:
            r = httpx.post(
                f"{self.url}/api/embed", json={"model": self.model, "input": texts}, timeout=120
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ModelError(f"Embedding model {self.model} is unavailable. Is Ollama running?") from e
        return unit(r.json()["embeddings"])
