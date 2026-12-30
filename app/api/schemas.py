from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]


class AskFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder: str = Field("", description="Only this folder and its subfolders", examples=["Policies"])
    file_names: list[str] = Field([], max_length=50)
    doc_ids: list[str] = Field([], max_length=50)
    file_type: Literal["", "document", "image"] = Field("", description="Empty means both")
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
    chunk: int = Field(description="Which piece of the file, counted from 0")
    folder: str
    section: str
    page: int | None
    link: str
    text: str
    type: str = Field(description="document, image or video")
    image_url: str = Field(description="A preview of the image; empty for documents")
    video_url: str = Field(description="The video; empty for other files")
    time: int | None = Field(description="The second of the video this comes from")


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
    progress: dict[str, int] = Field(description="Counts so far, updated while the sync runs")


FileId = Annotated[str, StringConstraints(pattern=r"^[\w-]{1,200}$")]


class PickedSync(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_ids: list[FileId] = Field(
        max_length=500, description="IDs of the chosen files and folders. Empty removes them all."
    )


class PickedItem(BaseModel):
    id: str
    name: str
    mime: str
    folder: str
    size: int
    link: str


class DriveConfig(BaseModel):
    """What the page needs to open the Google Picker. None of it is secret."""

    picker_ready: bool
    client_id: str
    api_key: str
    app_id: str
    folder_sync: bool = Field(description="Whether POST /sync-drive has a source to read")
    mime_types: list[str]


class ImageSearch(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"query": "a login page"}]},
    )

    query: Query
    filters: AskFilters = AskFilters()
    limit: int = Field(6, ge=1, le=20)


class ImageAbout(BaseModel):
    """What the vision model and OCR found in an image."""

    model_config = ConfigDict(extra="allow")  # date and camera, when the file has them

    kind: str
    description: str
    objects: list[str]
    details: str
    ocr_text: str
    width: int
    height: int


class ImageResult(BaseModel):
    file_id: str
    file_name: str
    source: str
    file_type: str = "image"
    folder: str
    link: str
    image_url: str
    about: ImageAbout


class Scene(BaseModel):
    time: float
    description: str


class VideoAbout(BaseModel):
    """What was heard and seen in a video."""

    duration: float
    language: str
    transcript: list[tuple[float, float, str]] = Field(description="start, end, text")
    scenes: list[Scene]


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
    begins: str = Field(description="The first words, for the preview on the page")
    archived: bool = Field(description="In one of the ARCHIVE_FOLDERS")
    image: ImageAbout | None = None
    image_url: str = Field("", description="A preview of an image, or a frame of a video")
    video: VideoAbout | None = None
    video_url: str = ""


class RemovedFile(BaseModel):
    id: str
    name: str
    folder: str
    mime: str


class DocumentText(BaseModel):
    doc_id: str
    file_name: str
    folder: str
    mime: str
    link: str
    text: str
