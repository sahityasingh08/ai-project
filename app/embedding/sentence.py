"""SentenceTransformers: a text model, and CLIP, which puts pictures and words in one space.

Text vectors and CLIP vectors come from different models, so they are never compared with
each other: each kind has its own index.
"""

import threading

from .embedder import Embedder, ModelError, unit


class _Model:
    """Loaded on first use, because importing PyTorch takes seconds."""

    def __init__(self, name: str):
        self.name = name
        self._model = None
        self._lock = threading.Lock()

    def encode(self, items):
        with self._lock:
            if self._model is None:
                try:
                    from sentence_transformers import SentenceTransformer

                    self._model = SentenceTransformer(self.name)
                except Exception as e:
                    raise ModelError(f"Embedding model {self.name} could not be loaded") from e
            return unit(self._model.encode(items, batch_size=32, show_progress_bar=False))


class SentenceEmbedder(Embedder):
    def __init__(self, model: str, cache):
        super().__init__(model, cache)
        self._st = _Model(model)
        if "/bge-" in model and "-en" in model:  # trained with this prefix for questions
            self.query_prefix = "Represent this sentence for searching relevant passages: "

    def _encode(self, texts):
        return self._st.encode(texts)


class ClipEmbedder:
    def __init__(self, model: str):
        self.model = model
        self._st = _Model(model)

    def dimension(self) -> int:
        return len(self.embed_text("size"))

    def embed_text(self, text: str):
        return self._st.encode([text])[0]

    def embed_image(self, image):
        return self._st.encode([image])[0]
