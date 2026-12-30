from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]


class AskFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder: str = Field("", description="Only this folder and its subfolders", examples=["Policies"])
    file_names: list[str] = Field([], max_length=50)
    doc_ids: list[str] = Field([], max_length=50)
    include_archived: bool = Field(False, description="Also use old versions and archive folders")


class AskRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"query": "What is our refund policy?"}]},
    )

    query: Query
    filters: AskFilters = AskFilters()
    top_k: int | None = Field(None, ge=1, le=15)


class Citation(BaseModel):
    file_name: str
    doc_id: str
    folder: str
    section: str
    page: int | None
    link: str
    text: str


class AskResponse(BaseModel):
    answer: str
    sources: list[str]
    found: bool
    citations: list[Citation]
    cached: bool


class SyncJob(BaseModel):
    job_id: str
    status: str = Field(description="running, completed or failed")
    started_at: str
    finished_at: str | None
    result: dict[str, int] | None
    error: str | None


class DocumentInfo(BaseModel):
    doc_id: str
    file_name: str
    folder: str
    mime: str
    status: str = Field(description="indexed, skipped or failed")
    reason: str
    warnings: list[str]
    chunks: int
    modified: str
