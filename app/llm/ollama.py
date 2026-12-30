import json
import time

import httpx

from ..embedding.embedder import ModelError


class OllamaChat:
    def __init__(self, url: str, model: str):
        self.url, self.model = url, model

    def ask_json(self, system: str, user: str, schema: dict, images: list[str] = ()) -> dict:
        """`images` are base64 JPEGs, for models that can see."""
        message = {"role": "user", "content": user}
        if images:
            message["images"] = list(images)
        body = {
            "model": self.model,
            "stream": False,
            "format": schema,  # Ollama forces the reply into this shape
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 1200},
            "messages": [
                {"role": "system", "content": system},
                message,
            ],
        }
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=300)
            if r.status_code >= 500:  # Ollama sometimes drops a request: one more try
                time.sleep(1)
                r = httpx.post(f"{self.url}/api/chat", json=body, timeout=300)
            r.raise_for_status()
            return json.loads(r.json()["message"]["content"])
        except httpx.HTTPError as e:
            raise ModelError(f"Model {self.model} is unavailable. Is Ollama running?") from e
        except ValueError as e:
            raise ModelError("The chat model returned a broken reply. Try again.") from e
