from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Filters:
    """Applied inside the search itself, so hidden text never reaches the LLM."""

    allow_restricted: bool = False
    include_archived: bool = False
    folder: str = ""
    file_names: list[str] = field(default_factory=list)
    doc_ids: list[str] = field(default_factory=list)


@dataclass
class Hit:
    id: str
    data: dict  # the stored fields, without the embedding
    similarity: float | None = None  # cosine; None when only the keywords matched


class SearchIndex(Protocol):
    name: str

    def ensure(self, dimension: int) -> bool:
        """Creates the index if needed. True means it is new and empty."""

    def clear(self) -> None: ...
    def replace(self, doc_id: str, rows: list[dict]) -> None: ...
    def update(self, doc_id: str, fields: dict) -> None: ...
    def delete(self, doc_id: str) -> None: ...
    def by_vector(self, vector, filters: Filters, size: int) -> list[Hit]: ...
    def by_keywords(self, text: str, filters: Filters, size: int) -> list[Hit]: ...
