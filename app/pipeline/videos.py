"""The synced videos on disk, so the page can play them from any second, and their posters."""

import hashlib
from pathlib import Path

from ..processing.videos import poster_jpeg


class VideoFiles:
    def __init__(self, data_dir: str):
        self.folder = Path(data_dir) / "videos"

    def _paths(self, file_id: str) -> tuple[Path, Path, Path]:
        name = hashlib.sha256(file_id.encode()).hexdigest()[:32]
        return tuple(self.folder / f"{name}.{end}" for end in ("video", "jpg", "new"))

    def stage(self, file_id: str, data: bytes) -> Path:
        """The old version stays playable until the new one has been read."""
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._paths(file_id)[2]
        path.write_bytes(data)
        return path

    def keep(self, file_id: str, poster):
        video, jpeg, staged = self._paths(file_id)
        staged.replace(video)
        jpeg.unlink(missing_ok=True)
        if poster:
            jpeg.write_bytes(poster_jpeg(poster))

    def discard(self, file_id: str):
        self._paths(file_id)[2].unlink(missing_ok=True)

    def video(self, file_id: str) -> Path | None:
        path = self._paths(file_id)[0]
        return path if path.exists() else None

    def poster(self, file_id: str) -> Path | None:
        path = self._paths(file_id)[1]
        return path if path.exists() else None

    def delete(self, file_id: str):
        for path in self._paths(file_id):
            path.unlink(missing_ok=True)
