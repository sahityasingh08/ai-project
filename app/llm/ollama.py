import json

import httpx

from ..embedding.ollama import ModelError


class OllamaChat:
    def __init__(self, url: str, model: str):
        self.url, self.model = url, model

    def ask_json(self, system: str, user: str, schema: dict) -> dict:
        body = {
            "model": self.model,
            "stream": False,
            "format": schema,  # Ollama forces the reply into this shape
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 700},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=180)
            r.raise_for_status()
            return json.loads(r.json()["message"]["content"])
        except httpx.HTTPError as e:
            raise ModelError(f"Chat model {self.model} is unavailable. Is Ollama running?") from e
        except ValueError as e:
            raise ModelError("The chat model returned a broken reply. Try again.") from e
