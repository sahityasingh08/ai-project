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
    file_type: str = ""  # "image" or "document"; empty = both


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
    def beginnings(self) -> dict[str, str]: ...  # file ID -> its first text


class Indexes:
    """The text index and the image index, kept in step. Their vectors come from different
    models, so a question is searched in each of them separately."""

    def __init__(self, text: SearchIndex, images: SearchIndex):
        self.text, self.images = text, images
        self.name = f"{text.name}+{images.name}"

    def ensure(self, text_dimension: int, image_dimension: int) -> bool:
        new = [self.text.ensure(text_dimension), self.images.ensure(image_dimension)]
        if any(new) and not all(new):
            self.clear()
        return any(new)

    def clear(self):
        self.text.clear()
        self.images.clear()

    def replace(self, doc_id, text_rows, image_rows):
        self.text.replace(doc_id, text_rows)
        if image_rows:
            self.images.replace(doc_id, image_rows)
        else:
            self.images.delete(doc_id)

    def update(self, doc_id, fields):
        self.text.update(doc_id, fields)
        self.images.update(doc_id, fields)

    def delete(self, doc_id):
        self.text.delete(doc_id)
        self.images.delete(doc_id)
