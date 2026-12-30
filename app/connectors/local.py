"""A folder on this computer that behaves like Drive, for trying the app without Google."""

import hashlib
import mimetypes
from datetime import datetime, timezone
from pathlib import Path

from ..processing.extract import DOCX
from .base import ConnectorError, RemoteFile

mimetypes.add_type(DOCX, ".docx")
mimetypes.add_type("text/markdown", ".md")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/heic", ".heic")
for kind, end in (("webm", ".webm"), ("x-matroska", ".mkv"), ("x-m4v", ".m4v")):
    mimetypes.add_type(f"video/{kind}", end)


class LocalFolder:
    def __init__(self, root: str):
        self.root = Path(root).expanduser().resolve()
        if not root or not self.root.is_dir():
            raise ConnectorError(f"LOCAL_FOLDER is not a folder: {root!r}")

    def list_files(self) -> list[RemoteFile]:
        files = []
        for path in sorted(self.root.rglob("*")):
            if not path.is_file() or path.is_symlink() or path.name.startswith("."):
                continue
            info = path.stat()
            folder = path.parent.relative_to(self.root).as_posix()
            files.append(
                RemoteFile(
                    # like a Drive ID, the inode survives a rename or a content change
                    id=f"local-{info.st_ino}",
                    name=path.name,
                    folder="" if folder == "." else folder,
                    mime=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                    fingerprint=hashlib.md5(path.read_bytes()).hexdigest(),
                    modified=datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
                    size=info.st_size,
                )
            )
        return files

    def download(self, file: RemoteFile) -> bytes:
        try:
            return (self.root / file.path).read_bytes()
        except OSError as e:
            raise ConnectorError(f"Cannot read {file.path}") from e
