"""Stand-ins for Google Drive, the embedding model and the chat model."""

import base64
import hashlib
import io
import re

import numpy as np
from PIL import Image

from app.connectors.drive import FOLDER, GOOGLE_DOC

ROOT = "root-folder"


class Reply:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code, self._body, self.content = status, body, content

    def json(self):
        return self._body


class FakeDriveSession:
    """Answers the same HTTP calls as the Drive API, two files per page."""

    def __init__(self):
        self.items = {ROOT: {"id": ROOT, "name": "root", "mimeType": FOLDER, "parent": None}}
        self.failures = []  # replies to give first
        self.broken_downloads = set()
        self.downloads = []

    def folder(self, name, parent=ROOT):
        self.items[name] = {"id": name, "name": name, "mimeType": FOLDER, "parent": parent}
        return name

    def file(self, file_id, name, data, mime="text/plain", parent=ROOT):
        item = {
            "id": file_id, "name": name, "mimeType": mime, "parent": parent, "data": data,
            "modifiedTime": hashlib.md5(data).hexdigest()[:8], "size": str(len(data)),
        }  # fmt: skip
        if mime != GOOGLE_DOC:
            item["md5Checksum"] = hashlib.md5(data).hexdigest()
        self.items[file_id] = item

    def get(self, url, params, timeout=None):
        if self.failures:
            return self.failures.pop(0)
        path = url.split("/drive/v3/files")[1].strip("/")
        if not path:
            parent = re.search(r"'(.+?)' in parents", params["q"])[1]
            found = [i for i in self.items.values() if i["parent"] == parent]
            start = int(params.get("pageToken", 0))
            body = {"files": found[start : start + 2]}
            if len(found) > start + 2:
                body["nextPageToken"] = str(start + 2)
            return Reply(body=body)
        file_id, _, export = path.partition("/")
        item = self.items.get(file_id)
        if not item:
            return Reply(404, {"error": {"errors": [{"reason": "notFound"}]}})
        if params.get("alt") == "media" or export:
            assert bool(export) == (item["mimeType"] == GOOGLE_DOC)
            self.downloads.append(file_id)
            if file_id in self.broken_downloads:
                return Reply(403, {"error": {"errors": [{"reason": "cannotDownload"}]}})
            return Reply(content=item["data"])
        body = {k: v for k, v in item.items() if k not in ("data", "parent")}
        return Reply(body={**body, "parents": [item["parent"]] if item["parent"] else []})


class FakeEmbedder:
    """Similar words give similar vectors."""

    model = "fake"

    def dimension(self):
        return 512

    def embed_query(self, text):
        v = np.zeros(512, dtype="float32")
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 512] += 1
        return v / max(np.linalg.norm(v), 1e-9)

    def embed_documents(self, texts):
        return [self.embed_query(t) for t in texts]


class FakeChat:
    """Answers with the text of the first source, and remembers what it was shown."""

    def __init__(self):
        self.prompts = []
        self.reply = None

    def ask_json(self, system, user, schema):
        self.prompts.append(user)
        first = user.split("[1] ")[1].split("\n\n[2]")[0].split("\n\nQUESTION")[0]
        return self.reply or {"found": True, "answer": first, "used_sources": [1]}


COLORS = {"red": (220, 30, 30), "green": (30, 180, 60), "blue": (30, 60, 220)}


def picture(color, size=(80, 60), kind="PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, COLORS[color]).save(out, kind)
    return out.getvalue()


def _color(image) -> str:
    pixel = image.convert("RGB").resize((1, 1)).getpixel((0, 0))
    return min(COLORS, key=lambda c: sum((a - b) ** 2 for a, b in zip(COLORS[c], pixel)))


class FakeClip:
    """Knows three colours, in pictures and in words."""

    model = "fake-clip"

    def dimension(self):
        return 4

    def _vector(self, name):
        return np.eye(4, dtype="float32")[[*COLORS, ""].index(name)]

    def embed_image(self, image):
        return self._vector(_color(image))

    def embed_text(self, text):
        return self._vector(next((c for c in COLORS if c in text.lower()), ""))


class FakeTranscriber:
    model = "fake-whisper"

    def __init__(self):
        self.heard = 0

    def transcribe(self, path):
        self.heard += 1
        lines = [[0.0, 2.0, "Welcome to the demo."], [2.0, 5.0, "The launch moved to March."]]
        return {"language": "en", "lines": lines}


class FakeVision(FakeChat):
    """Describes a picture by its colour; answers like FakeChat, using the first image."""

    model = "fake-vision"

    def __init__(self):
        super().__init__()
        self.described = 0
        self.seen = []  # colours of the pictures sent along with each question

    def ask_json(self, system, user, schema, images=()):
        colors = [_color(Image.open(io.BytesIO(base64.b64decode(i)))) for i in images]
        if "kind" in schema["properties"]:
            self.described += 1
            return {
                "kind": "diagram", "description": f"A {colors[0]} approval diagram.",
                "objects": ["box"], "details": "Manager approves, then finance pays.",
                **({"text": f"Step {colors[0]}"} if "text" in schema["properties"] else {}),
            }  # fmt: skip
        self.prompts.append(user)
        self.seen.append(colors)
        n, text = re.search(r"\[(\d+)\] IMAGE (.*?)(?:\n\n\[|\n\nQUESTION)", user, re.S).groups()
        return self.reply or {"found": True, "answer": text, "used_sources": [int(n)]}
