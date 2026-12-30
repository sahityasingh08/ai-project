"""The downloaded images on disk: the original, and a JPEG that every browser can show."""

import hashlib
from pathlib import Path

from PIL import Image

from ..processing.images import Picture, for_model, to_jpeg


class ImageFiles:
    def __init__(self, data_dir: str):
        self.folder = Path(data_dir) / "images"

    def _paths(self, file_id: str) -> tuple[Path, Path]:
        name = hashlib.sha256(file_id.encode()).hexdigest()[:32]  # safe whatever the ID contains
        return self.folder / f"{name}.original", self.folder / f"{name}.jpg"

    def save(self, file_id: str, data: bytes, picture: Picture):
        self.folder.mkdir(parents=True, exist_ok=True)
        original, preview = self._paths(file_id)
        original.write_bytes(data)
        preview.write_bytes(to_jpeg(picture.pixels, 1280))

    def preview(self, file_id: str) -> Path | None:
        path = self._paths(file_id)[1]
        return path if path.exists() else None

    def for_model(self, file_id: str) -> str:
        """Smaller than for the first description: that one already holds the fine print."""
        with Image.open(self._paths(file_id)[1]) as image:
            return for_model(image, 1024)

    def delete(self, file_id: str):
        for path in self._paths(file_id):
            path.unlink(missing_ok=True)
