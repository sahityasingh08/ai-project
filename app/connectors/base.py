from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RemoteFile:
    id: str
    name: str
    folder: str  # path below the synced folder, e.g. "Policies/2026"; "" for the top level
    mime: str
    fingerprint: str  # changes when the content changes
    modified: str = ""
    size: int = 0
    link: str = ""

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}" if self.folder else self.name


class ConnectorError(Exception):
    """The source could not be reached or read. The next sync may work."""


class Connector(Protocol):
    def list_files(self) -> list[RemoteFile]:
        """Every file, or an error. Never a partial list: missing files get deleted."""

    def download(self, file: RemoteFile) -> bytes: ...
